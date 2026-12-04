"""CMS view logic.

Template context inventory and authentication coverage are catalogued in
``docs/development/frontend-guidelines.md`` to aid upcoming template refactors.
"""

from tempfile import TemporaryDirectory
from io import BytesIO

import copy
import csv
import json
import logging
import os
from datetime import date, datetime, timedelta, timezone as dt_timezone
import json
from decimal import Decimal
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from dal import autocomplete
from django import forms
from django.apps import apps
from django.db import models, transaction
from django.db.models import (
    Case, CharField, Count, Exists, F, IntegerField, Max, Min, OuterRef, Prefetch,
    Q, Subquery, Sum, Value, When,
)
from django.db.models.expressions import Window
from django.db.models.functions import Cast, Coalesce, Concat, Greatest, Lower, Replace, TruncDate, TruncMonth, TruncWeek, Trim
from django.db.models.functions.window import RowNumber
from django.http import HttpRequest, JsonResponse
from django.utils.decorators import method_decorator
from django.utils.functional import Promise
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django_filters.views import FilterView
from .filters import (
    AccessionFilter,
    PreparationFilter,
    ReferenceFilter,
    FieldSlipFilter,
    LocalityFilter,
    PlaceFilter,
    DrawerRegisterFilter,
    StorageFilter,
    SpecimenListPageFilter,
    SpecimenListRowCandidateFilter,
)


from django.views.generic import DetailView
from django.core.files.storage import FileSystemStorage
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.conf import settings

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.mixins import (
    LoginRequiredMixin,
    PermissionRequiredMixin,
    UserPassesTestMixin,
)
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.forms import BaseFormSet, formset_factory, modelformset_factory
from django.forms.widgets import Media as FormsMedia
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.contrib.contenttypes.models import ContentType
from django.shortcuts import get_object_or_404, render, redirect
from django.urls import reverse_lazy, reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _, ngettext
from django.utils.dateparse import parse_date, parse_datetime
from django.utils.timezone import now
from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView, FormView, TemplateView
from PIL import Image, ImageOps
from django.core.serializers.json import DjangoJSONEncoder
from django.core.exceptions import PermissionDenied
from .taxonomy.combined import TaxonomySyncService
from .taxon_identity import normalize_taxon_label, parse_taxon_label
from .geometry_projection import ARC1960_EPSGS, MAP_EPSGS, GeometryProjectionError, geometry_for_map

User = get_user_model()

from cms.forms import (
    AccessionBatchForm,
    AccessionCommentForm,
    AccessionForm,
    AccessionFieldSlipForm,
    AccessionGeologyForm,
    AccessionNumberSelectForm,
    AccessionNumberSeriesAdminForm,
    AccessionRowIdentificationForm,
    AccessionMediaUploadForm,
    AccessionRowSpecimenForm,
    AccessionRowUpdateForm,
    AccessionReferenceMergeSelectionForm,
    AccessionReferenceForm,
    AddAccessionRowForm,
    DrawerRegisterForm,
    FieldSlipForm,
    FieldSlipMergeForm,
    GeometryForm,
    LocalityForm,
    ManualQCImportForm,
    ManualImportSummary,
    MediaUploadForm,
    NatureOfSpecimenForm,
    PlaceForm,
    PreparationApprovalForm,
    PreparationForm,
    PreparationMediaUploadForm,
    ReferenceForm,
    ReferenceDocumentUploadForm,
    ReferenceWidget,
    ScanUploadForm,
    SpecimenCompositeForm,
    SpecimenListRowCandidateFormSet,
    StorageForm,
    ensure_manual_qc_permission,
    SpecimenListUploadForm,
)

from cms.manual_import import parse_accession_number
from cms.models import (
    Accession,
    AccessionNumberSeries,
    AccessionFieldSlip,
    AccessionReference,
    AccessionRow,
    Collection,
    Comment,
    FieldSlip,
    Geometry,
    Media,
    NatureOfSpecimen,
    Identification,
    Preparation,
    PreparationMedia,
    Reference,
    ReferenceDocument,
    SpecimenGeology,
    Storage,
    Taxon,
    TaxonExternalSource,
    Locality,
    Place,
    PlaceType,
    PlaceRelation,
    PreparationStatus,
    InventoryStatus,
    UnexpectedSpecimen,
    DrawerRegister,
    Scanning,
    Element,
    Person,
    MediaQCLog,
    MediaQCComment,
    LLMUsageRecord,
    SpecimenListPDF,
    SpecimenListPage,
    SpecimenListRowCandidate,
    SedimentaryFeature,
    FossilGroup,
    PreservationState,
    CollectionMethod,
    GrainSize,
    CollectionPosition,
    MatrixAssociation,
)
from django.shortcuts import render
from .models import Media
from plotly.io import to_html
import plotly.graph_objects as go
from datetime import datetime, timedelta
from django.utils import timezone
from .models import Accession
from django.db.models import Count




from cms.merge import MERGE_REGISTRY, MergeMixin, merge_records
from cms.merge.services import (
    build_accession_reference_field_selection_form,
    merge_accession_reference_candidates,
)
from cms.merge.fuzzy import score_candidates
from cms.taxon_identity import normalize_taxon_label
from cms.resources import FieldSlipResource
from .utils import (
    build_accession_identification_maps,
    build_history_entries,
    current_identification_key,
    iter_current_identifications,
)
from cms.utils import generate_accessions_from_series
from cms.upload_processing import (
    find_uploaded_scans, process_file, queue_specimen_list_processing, scan_upload_lock,
)
from cms.ocr_processing import (
    process_pending_scans,
    describe_accession_conflicts,
    normalize_fragments_value,
)
from cms.qc import (
    build_preview_accession,
    diff_media_payload,
    ident_payload_has_meaningful_data as qc_ident_payload_has_meaningful_data,
    interpreted_value as qc_interpreted_value,
)
from cms import scanning_utils
from cms.services.review_locks import (
    SPECIMEN_LIST_LOCK_TTL_SECONDS,
    acquire_review_lock,
    lock_is_expired,
    release_review_lock,
)
from cms.permissions import can_approve_specimen_list_page, can_override_review_lock
from cms.services.review_approval import approve_page, approve_row
from formtools.wizard.views import SessionWizardView

_ident_payload_has_meaningful_data = qc_ident_payload_has_meaningful_data
_interpreted_value = qc_interpreted_value

def is_collection_manager(user):
    if not getattr(user, "is_authenticated", False):
        return False
    return user.is_superuser or user.groups.filter(name="Collection Managers").exists()


def can_view_fieldslips(user):
    return user.is_authenticated and (
        user.is_superuser
        or user.groups.filter(name__in=["Collection Managers", "Curators"]).exists()
    )


class CollectionManagerAccessMixin(UserPassesTestMixin):
    def test_func(self):
        return is_collection_manager(self.request.user) or self.request.user.is_superuser


@login_required
@user_passes_test(is_collection_manager)
def media_report_view(request):
    range_options = {
        "30": {"label": "Last 30 days", "days": 30, "trunc": TruncDate, "freq": "D"},
        "90": {"label": "Last 90 days", "days": 90, "trunc": TruncDate, "freq": "D"},
        "365": {"label": "Last 12 months", "days": 365, "trunc": TruncWeek, "freq": "W-MON"},
        "all": {"label": "All time", "days": None, "trunc": TruncMonth, "freq": "MS"},
    }
    selected_range = request.GET.get("range", "90")
    if selected_range not in range_options:
        selected_range = "90"
    range_config = range_options[selected_range]

    media_queryset = Media.objects.all()
    total_files = media_queryset.count()

    if total_files == 0:
        context = {
            'chart_html': None,
            'progress_chart_html': None,
            'summary': None,
            'message': 'No media data available for reporting yet.',
            'range_options': range_options,
            'selected_range': selected_range,
        }
        return render(request, 'reports/media_report.html', context)

    # ======== OCR STATUS SUMMARY =========
    status_labels = {
        'pending': 'Pending OCR',
        'completed': 'Completed',
        'failed': 'Failed',
    }
    status_counts = {
        row['ocr_status']: row['count']
        for row in media_queryset.values('ocr_status').annotate(count=Count('pk'))
    }
    counts = [
        {
            'OCR Status': status_labels.get(status, status.replace('_', ' ').title()),
            'Count': int(status_counts.get(status, 0)),
        }
        for status, _label in Media.OCRStatus.choices
    ]

    completed = int(status_counts.get(Media.OCRStatus.COMPLETED, 0))
    completion_rate = (completed / total_files * 100) if total_files > 0 else 0

    fig1 = go.Figure(data=go.Bar(
        x=[row["OCR Status"] for row in counts],
        y=[row["Count"] for row in counts],
        text=[row["Count"] for row in counts],
        textposition='outside',
        marker_color=["#0f6663", "#2e6f4e", "#c27d13"],
        hovertemplate="<b>%{x}</b><br>Files: %{y}<extra></extra>",
    ))
    fig1.update_layout(
        title="OCR Status Summary of Media Files",
        plot_bgcolor='#ffffff',
        paper_bgcolor='#ffffff',
        title_font_size=22,
        title_font_color='#2c3e50',
        font=dict(size=14),
        xaxis_title="OCR Status",
        yaxis_title="Number of Files",
        xaxis_tickangle=-15,
        showlegend=False
    )
    chart_html = to_html(
        fig1,
        full_html=False,
        include_plotlyjs='cdn',
        config={'displayModeBar': False, 'responsive': True},
    )

    # ======== UPLOAD PROGRESS =========
    report_queryset = media_queryset
    if range_config["days"] is not None:
        report_start = timezone.now() - timedelta(days=range_config["days"])
        report_queryset = report_queryset.filter(created_on__gte=report_start)

    progress_data = list(
        report_queryset
        .annotate(period=range_config["trunc"]("created_on"))
        .values("period")
        .annotate(new_media=Count("pk"))
        .order_by("period")
    )
    if progress_data:
        progress_periods = []
        progress_counts = []
        progress_totals = []
        running_total = 0
        for row in progress_data:
            count = int(row["new_media"])
            running_total += count
            progress_periods.append(row["period"])
            progress_counts.append(count)
            progress_totals.append(running_total)

        if len(progress_periods) == 1:
            interval = timedelta(
                days=7 if range_config["freq"].startswith("W") else 30 if range_config["freq"] == "MS" else 1
            )
            progress_periods.insert(0, progress_periods[0] - interval)
            progress_counts.insert(0, 0)
            progress_totals.insert(0, 0)

        fig2 = go.Figure(data=go.Scatter(
            x=progress_periods,
            y=progress_totals,
            customdata=progress_counts,
            mode="lines+markers",
            line=dict(color="#2e6f4e", width=3, shape="spline"),
            marker=dict(size=7, color="#2e6f4e", line=dict(width=1, color="#ffffff")),
            fill="tozeroy",
            fillcolor="rgba(46, 111, 78, 0.12)",
            hovertemplate=(
                "<b>%{x|%Y-%m-%d}</b><br>"
                "Total in range: %{y}<br>"
                "New in period: %{customdata}<extra></extra>"
            ),
        ))
        xaxis_config = dict(gridcolor="#f1ebe2", tickformat="%b %d, %Y")
        if len(progress_periods) <= 10:
            xaxis_config.update(
                tickmode="array",
                tickvals=progress_periods,
                ticktext=[period.strftime("%b %d, %Y") for period in progress_periods],
            )

        fig2.update_layout(
            title=f"Media Upload Progress ({range_config['label']})",
            xaxis_title="Period",
            yaxis_title="Cumulative media records",
            plot_bgcolor='#ffffff',
            paper_bgcolor='#ffffff',
            font=dict(size=14, color="#3f2a1d"),
            hovermode="x unified",
            showlegend=False,
            yaxis=dict(rangemode="tozero", gridcolor="#eadfce", tickformat=",d"),
            xaxis=xaxis_config,
            margin=dict(l=48, r=24, t=64, b=48),
        )
        progress_chart_html = to_html(
            fig2,
            full_html=False,
            include_plotlyjs=False,
            config={'displayModeBar': False, 'responsive': True},
        )
    else:
        progress_chart_html = None

    context = {
        'chart_html': chart_html,
        'progress_chart_html': progress_chart_html,
        'summary': {
            'total': total_files,
            'completed': completed,
            'completion_rate': round(completion_rate, 2)
        },
        'range_options': range_options,
        'selected_range': selected_range,
    }
    return render(request, 'reports/media_report.html', context)


REVIEW_REPORT_ROLES = {
    "intern": {
        "label": "Intern",
        "user_field": "intern_checked_by",
        "date_field": "intern_checked_on",
    },
    "expert": {
        "label": "Expert",
        "user_field": "expert_checked_by",
        "date_field": "expert_checked_on",
    },
}


def _review_report_date_bounds(period, start_date_value, end_date_value):
    today = timezone.localdate()
    if period == "weekly":
        return today - timedelta(days=6), today
    if period == "monthly":
        return today - timedelta(days=29), today
    if period == "custom":
        start_date = start_date_value
        end_date = end_date_value
        if start_date and end_date and start_date > end_date:
            start_date, end_date = end_date, start_date
        return start_date, end_date
    return None, None


class ReviewReportDateRangeForm(forms.Form):
    start_date = forms.DateField(required=False)
    end_date = forms.DateField(required=False)


@login_required
@user_passes_test(is_collection_manager)
def review_report_view(request):
    selected_role = request.GET.get("role", "intern")
    if selected_role not in REVIEW_REPORT_ROLES:
        selected_role = "intern"
    role_config = REVIEW_REPORT_ROLES[selected_role]
    selected_period = request.GET.get("period", "weekly")
    if selected_period not in {"weekly", "monthly", "custom", "all"}:
        selected_period = "weekly"

    date_form = ReviewReportDateRangeForm(
        request.GET if selected_period == "custom" else None
    )
    dates_valid = date_form.is_valid() if selected_period == "custom" else True
    if selected_period == "custom":
        if dates_valid:
            start_date, end_date = _review_report_date_bounds(
                selected_period,
                date_form.cleaned_data["start_date"],
                date_form.cleaned_data["end_date"],
            )
        else:
            start_date = end_date = None
    else:
        start_date, end_date = _review_report_date_bounds(selected_period, None, None)
    selected_user_id = request.GET.get("reviewer") or ""
    if selected_user_id and not selected_user_id.isdigit():
        selected_user_id = ""
    generated = "generate" in request.GET

    reviewed_media = Media.objects.filter(
        Q(intern_checked_by=OuterRef("pk"), intern_checked_on__isnull=False)
        | Q(expert_checked_by=OuterRef("pk"), expert_checked_on__isnull=False)
    )
    reviewers = User.objects.filter(Exists(reviewed_media)).order_by("username")

    summary = None
    chart_html = None
    message = "Choose a reviewer role, period, and reviewer, then generate the report."

    if generated and dates_valid:
        date_field = role_config["date_field"]
        user_field = role_config["user_field"]
        queryset = Media.objects.select_related(user_field).filter(
            **{f"{date_field}__isnull": False}
        )
        if selected_user_id:
            queryset = queryset.filter(**{f"{user_field}_id": selected_user_id})
        if start_date:
            queryset = queryset.filter(**{f"{date_field}__date__gte": start_date})
        if end_date:
            queryset = queryset.filter(**{f"{date_field}__date__lte": end_date})

        queryset = queryset.order_by(date_field, "pk")
        reviewed_records = queryset.count()
        records_rearranged = queryset.filter(rows_rearranged=True).count()
        first_record = queryset.first()
        latest_record = queryset.last()

        daily_rows = list(
            queryset.annotate(review_day=TruncDate(date_field))
            .values("review_day")
            .annotate(review_count=Count("pk"))
            .order_by("review_day")
        )
        if daily_rows:
            review_days = [row["review_day"] for row in daily_rows]
            review_counts = [int(row["review_count"]) for row in daily_rows]
            active_days = len(review_days)

            per_day_fig = go.Figure(data=go.Bar(
                x=review_days,
                y=review_counts,
                marker_color="#0f6663",
                text=review_counts,
                textposition="outside",
                hovertemplate="<b>%{x|%b %-d, %Y}</b><br>Reviews: %{y}<extra></extra>",
            ))
            per_day_fig.update_layout(
                title="Reviews per day",
                xaxis_title="Review date",
                yaxis_title="Reviewed records",
                plot_bgcolor="#ffffff",
                paper_bgcolor="#ffffff",
                font=dict(size=14, color="#213635"),
                showlegend=False,
                yaxis=dict(rangemode="tozero", gridcolor="#dce5e2", tickformat=",d"),
                margin=dict(l=48, r=24, t=64, b=48),
            )
            chart_html = to_html(
                per_day_fig,
                full_html=False,
                include_plotlyjs="cdn",
                config={"displayModeBar": False, "responsive": True},
            )
        elif reviewed_records == 0:
            active_days = 0
            message = "No review records match the selected filters."
        else:
            active_days = 0

        summary = {
            "reviewed_records": reviewed_records,
            "active_days": active_days,
            "average_per_day": round(reviewed_records / active_days, 1) if active_days else 0,
            "records_rearranged": records_rearranged,
            "first_review": getattr(first_record, date_field, None) if first_record else None,
            "latest_review": getattr(latest_record, date_field, None) if latest_record else None,
            "role_label": role_config["label"],
        }

    context = {
        "role_options": REVIEW_REPORT_ROLES,
        "selected_role": selected_role,
        "period_options": {
            "weekly": "Weekly",
            "monthly": "Monthly",
            "custom": "Specific days",
            "all": "All time",
        },
        "selected_period": selected_period,
        "start_date": start_date,
        "end_date": end_date,
        "date_form": date_form,
        "reviewers": reviewers,
        "selected_user_id": selected_user_id,
        "generated": generated,
        "summary": summary,
        "chart_html": chart_html,
        "message": message,
    }
    return render(request, "reports/review_report.html", context)

@login_required
@user_passes_test(is_collection_manager)
def taxonomy_identification_cleanup_report(request):
    """List current identifications that need taxonomy cleanup."""

    if request.method == "POST" and request.POST.get("identification_id"):
        identification = get_object_or_404(Identification, pk=request.POST.get("identification_id"))
        name = normalize_taxon_label(identification.taxon_verbatim or identification.taxon)
        if not name:
            messages.error(request, _("This identification has no taxon value to synchronize."))
        else:
            try:
                service = TaxonomySyncService()
                preview = service.preview_for_name(name)
                result = service._apply(preview)
                if result.ok:
                    messages.success(request, _("Taxon '%(name)s' was synchronized.") % {"name": name})
                else:
                    issue_messages = []
                    for issue in preview.issues:
                        context = ", ".join(f"{key}: {value}" for key, value in issue.context.items())
                        description = f"{issue.code}: {issue.message}"
                        if context:
                            description += f" ({context})"
                        issue_messages.append(description)
                    messages.warning(request, _("Taxon '%(name)s' could not be synchronized: %(issues)s") % {
                        "name": name,
                        "issues": "; ".join(issue_messages) or _("no exact match"),
                    })
            except Exception as exc:
                messages.error(request, _("Taxon '%(name)s' could not be synchronized: %(error)s") % {
                    "name": name, "error": exc,
                })
        return redirect("taxonomy_identification_cleanup_report")

    # Keep this expression aligned with ``normalize_taxon_label`` for normal
    # catalogue values. Repeating Replace collapses runs of spaces without
    # loading all taxonomy names or identifications into Python.
    def normalized_name(field_name):
        expression = Lower(Coalesce(F(field_name), Value("")))
        for whitespace in ("\t", "\n", "\r", "\v", "\f"):
            expression = Replace(expression, Value(whitespace), Value(" "))
        expression = Trim(expression)
        for _ in range(8):
            expression = Replace(expression, Value("  "), Value(" "))
        return expression

    # Select one current identification per accession row in SQL. Dates win;
    # otherwise a positive numeric reference year wins; creation time and ID
    # settle ties. This is the same ordering as current_identification_key().
    positive_year = Q(reference__year__regex=r"^0*[1-9][0-9]*$")
    current_identifications = (
        Identification.objects.annotate(
            _current_priority=Case(
                When(date_identified__isnull=False, then=Value(2)),
                When(positive_year, then=Value(1)),
                default=Value(0),
                output_field=IntegerField(),
            ),
            _reference_year=Cast(
                Case(
                    When(positive_year, then=F("reference__year")),
                    default=Value("0"),
                    output_field=CharField(),
                ),
                IntegerField(),
            ),
        ).annotate(
            _undated_reference_year=Case(
                When(date_identified__isnull=True, then=F("_reference_year")),
                default=Value(0),
                output_field=IntegerField(),
            ),
        ).annotate(
            _current_position=Window(
                expression=RowNumber(),
                partition_by=[F("accession_row_id")],
                order_by=[
                    F("_current_priority").desc(),
                    F("date_identified").desc(nulls_last=True),
                    F("_undated_reference_year").desc(),
                    F("created_on").desc(),
                    F("pk").desc(),
                ],
            )
        ).filter(_current_position=1)
    )
    active_taxa = Taxon.objects.filter(is_active=True).annotate(
        _normalized_name=normalized_name("taxon_name")
    )
    queryset = Identification.objects.filter(
        pk__in=Subquery(current_identifications.values("pk"))
    ).annotate(
        _normalized_taxon=normalized_name("taxon"),
        _normalized_verbatim=normalized_name("taxon_verbatim"),
    ).annotate(
        _matches_taxonomy=Exists(
            active_taxa.filter(_normalized_name=OuterRef("_normalized_taxon"))
        )
    ).filter(
        Q(_normalized_taxon="") & ~Q(_normalized_verbatim="")
        | (
            ~Q(_normalized_taxon="")
            & Q(taxon_record__isnull=True)
            & Q(_matches_taxonomy=False)
        )
    ).select_related(
        "accession_row__accession__collection",
        "accession_row__accession__specimen_prefix",
        "reference",
        "taxon_record",
    ).order_by("accession_row_id", "pk")
    taxon_filter = request.GET.get("taxon", "").strip()
    verbatim_filter = request.GET.get("taxon_verbatim", "").strip()
    issue_filter = request.GET.get("issue", "").strip()
    if taxon_filter:
        queryset = queryset.filter(taxon__icontains=taxon_filter)
    if verbatim_filter:
        queryset = queryset.filter(taxon_verbatim__icontains=verbatim_filter)
    if issue_filter == "missing":
        queryset = queryset.filter(_normalized_taxon="")
    elif issue_filter == "unmatched":
        queryset = queryset.exclude(_normalized_taxon="")

    # "Invalid" names can never match GBIF/NOW (numbers, special characters,
    # more than three words); "potential" names pass the same check and may be
    # unsynced or misspelled. Selecting both (or neither) applies no filter.
    invalid_filter = request.GET.get("invalid_names") == "1"
    potential_filter = request.GET.get("potential_names") == "1"
    if invalid_filter != potential_filter:
        wanted_valid = potential_filter
        matching_pks = [
            pk for pk, verbatim, taxon in queryset.values_list("pk", "taxon_verbatim", "taxon")
            if parse_taxon_label(verbatim or taxon).valid == wanted_valid
        ]
        queryset = queryset.filter(pk__in=matching_pks)

    distinct_source_taxa = [
        value
        for value in queryset.exclude(taxon__isnull=True)
        .exclude(taxon="")
        .exclude(_normalized_taxon="")
        .order_by()
        .values_list("_normalized_taxon", flat=True)
        .distinct()[:2]
        if value
    ]
    bulk_source_taxon = distinct_source_taxa[0] if len(distinct_source_taxa) == 1 else ""
    bulk_edit_enabled = bool(bulk_source_taxon)

    if request.method == "POST":
        selected = list(queryset) if bulk_edit_enabled else []
        target_taxon = request.POST.get("target_taxon", "").strip()
        target_qualifier = request.POST.get("target_qualifier", "").strip()
        if not selected:
            messages.error(request, _("Bulk replacement requires a filtered list with one source Taxon value."))
        elif not target_taxon:
            messages.error(request, _("Enter a replacement Taxon value."))
        else:
            for item in selected:
                item.taxon_verbatim = target_taxon
                if target_qualifier:
                    item.identification_qualifier = target_qualifier
                item.save()
            messages.success(request, _("Updated %(count)d identification(s).") % {"count": len(selected)})
        return redirect("taxonomy_identification_cleanup_report")

    queryset = queryset.annotate(
        _same_taxon_count=Case(
            When(_normalized_taxon="", then=Value(0)),
            default=Window(
                expression=Count("pk"),
                partition_by=[F("_normalized_taxon")],
            ),
            output_field=IntegerField(),
        )
    ).order_by("-_same_taxon_count", "accession_row_id", "pk")
    paginator = Paginator(queryset, 100)
    page_obj = paginator.get_page(request.GET.get("page", 1))
    identifications = list(page_obj.object_list)
    for identification in identifications:
        identification.cleanup_reason = (
            "missing_taxon"
            if not identification._normalized_taxon
            else "unmatched_taxon"
        )
        identification.same_taxon_count = identification._same_taxon_count
        parsed_name = parse_taxon_label(identification.taxon_verbatim or identification.taxon)
        identification.name_invalid_reason = "" if parsed_name.valid else parsed_name.reason
    return render(
        request,
        "reports/taxonomy_identification_cleanup.html",
        {
            "identifications": identifications,
            "total_count": paginator.count,
            "page_number": page_obj.number,
            "has_previous": page_obj.has_previous(),
            "has_next": page_obj.has_next(),
            "page_obj": page_obj,
            "is_paginated": page_obj.paginator.num_pages > 1,
            "taxon_filter": taxon_filter,
            "verbatim_filter": verbatim_filter,
            "issue_filter": issue_filter,
            "invalid_filter": invalid_filter,
            "potential_filter": potential_filter,
            "bulk_source_taxon": bulk_source_taxon,
            "bulk_edit_enabled": bulk_edit_enabled,
            "bulk_count": paginator.count if bulk_edit_enabled else 0,
        },
    )


#accession distribution report
@login_required
@user_passes_test(is_collection_manager)
def accession_distribution_report(request):
    """
    Generates a report showing the distribution of accessions per locality.
    """
    date_bounds = Accession.objects.aggregate(
        first_day=Min(TruncDate("created_on")),
        latest_day=Max(TruncDate("created_on")),
    )
    first_day = date_bounds["first_day"]
    latest_day = date_bounds["latest_day"]
    if first_day is None or latest_day is None:
        return render(request, 'reports/accession_distribution.html', {
            'message': 'No accession data available yet.'
        })

    date_span = (latest_day - first_day).days
    if date_span > 180:
        progress_rows = (
            Accession.objects
            .annotate(period=TruncWeek("created_on"))
            .values("period")
            .annotate(new_accessions=Count("pk"))
            .order_by("period")
        )
        xaxis_title = "Week"
        chart_title = "Accession Data Progress by Week"
    else:
        progress_rows = (
            Accession.objects
            .annotate(period=TruncDate("created_on"))
            .values("period")
            .annotate(new_accessions=Count("pk"))
            .order_by("period")
        )
        xaxis_title = "Date"
        chart_title = "Accession Data Progress by Day"

    progress_periods = []
    progress_counts = []
    progress_totals = []
    running_total = 0
    for row in progress_rows:
        count = int(row["new_accessions"])
        running_total += count
        progress_periods.append(row["period"])
        progress_counts.append(count)
        progress_totals.append(running_total)

    if len(progress_periods) == 1:
        interval = timedelta(weeks=1 if xaxis_title == "Week" else 0, days=0 if xaxis_title == "Week" else 1)
        progress_periods.insert(0, progress_periods[0] - interval)
        progress_counts.insert(0, 0)
        progress_totals.insert(0, 0)

    progress_total = progress_totals[-1] if progress_totals else 0
    progress_new_latest = progress_counts[-1] if progress_counts else 0

    fig_progress = go.Figure(data=go.Scatter(
        x=progress_periods,
        y=progress_totals,
        mode='lines+markers',
        name='Total accessions',
        line=dict(color='#2e6f4e', width=3, shape='spline'),
        marker=dict(size=7, color='#2e6f4e', line=dict(width=1, color='#ffffff')),
        fill='tozeroy',
        fillcolor='rgba(46, 111, 78, 0.12)',
        customdata=progress_counts,
        hovertemplate=(
            '<b>%{x|%Y-%m-%d}</b><br>'
            'Total accessions: %{y}<br>'
            'New in period: %{customdata}<extra></extra>'
        ),
    ))
    xaxis_config = dict(gridcolor='#f1ebe2', tickformat='%b %d, %Y')
    if len(progress_periods) <= 10:
        xaxis_config.update(
            tickmode='array',
            tickvals=progress_periods,
            ticktext=[period.strftime('%b %d, %Y') for period in progress_periods],
        )
    fig_progress.update_layout(
        title=chart_title,
        xaxis_title=xaxis_title,
        yaxis_title='Cumulative accessions',
        plot_bgcolor='#ffffff',
        paper_bgcolor='#ffffff',
        font=dict(size=14, color='#3f2a1d'),
        hovermode='x unified',
        showlegend=False,
        margin=dict(l=48, r=24, t=64, b=48),
        yaxis=dict(rangemode='tozero', gridcolor='#eadfce', dtick=1, tickformat=',d'),
        xaxis=xaxis_config,
    )
    chart_progress = to_html(
        fig_progress,
        full_html=False,
        include_plotlyjs='cdn',
        config={'displayModeBar': False, 'responsive': True},
    )

    # --- Locality-based chart ---
    locality_table = list(
        Accession.objects
        .values("specimen_prefix__name")
        .annotate(total_accessions=Count("pk"))
        .order_by("-total_accessions", "specimen_prefix__name")
    )
    locality_table = [
        {
            "Locality": row["specimen_prefix__name"] or "Unknown",
            "Accessions": int(row["total_accessions"]),
        }
        for row in locality_table
    ]
    chart_localities = locality_table[:25]
    fig_locality = go.Figure(data=go.Bar(
        x=[row["Locality"] for row in chart_localities],
        y=[row["Accessions"] for row in chart_localities],
        text=[row["Accessions"] for row in chart_localities],
        textposition='outside',
        marker_color='#0f6663',
        hovertemplate='<b>%{x}</b><br>Accessions: %{y}<extra></extra>',
    ))
    fig_locality.update_layout(
        title='Accessions per Locality',
        xaxis_title='Locality',
        yaxis_title='Number of Accessions',
        xaxis_tickangle=-30,
        showlegend=False,
        plot_bgcolor='#ffffff',
        paper_bgcolor='#ffffff'
    )

    chart_locality = to_html(
        fig_locality,
        full_html=False,
        include_plotlyjs=False if chart_progress else 'cdn',
        config={'displayModeBar': False, 'responsive': True},
    )

    context = {
        'chart_progress': chart_progress,
        'chart_locality': chart_locality,
        'locality_table': locality_table,
        'progress_summary': {
            'total': progress_total,
            'latest_period': progress_new_latest,
        },
    }

    return render(request, 'reports/accession_distribution.html', context)







class FieldSlipAutocomplete(LoginRequiredMixin, autocomplete.Select2QuerySetView):
    raise_exception = True

    def get_queryset(self):
        qs = FieldSlip.objects.all()
        if self.q:
            qs = qs.filter(
                field_number__icontains=self.q
            ) | qs.filter(
                verbatim_locality__icontains=self.q
            )
        return qs


class ReferenceAutocomplete(LoginRequiredMixin, View):
    """Serve reference choices for Select2 widgets without relying on cache."""

    http_method_names = ["get"]
    raise_exception = True

    def get(self, request, *args, **kwargs):
        widget = ReferenceWidget()
        term = (request.GET.get("term") or "").strip()

        queryset = widget.filter_queryset(request, term, widget.get_queryset())
        limit = getattr(widget, "max_results", 25)

        objects = list(queryset[: limit + 1])
        has_more = len(objects) > limit
        if has_more:
            objects = objects[:limit]

        results = [
            {"id": obj.pk, "text": widget.label_from_instance(obj)}
            for obj in objects
        ]

        return JsonResponse({"results": results, "more": has_more})


class MergeCandidateAdminView(LoginRequiredMixin, TemplateView):
    """Render the administrative interface for locating merge candidates."""

    template_name = "admin/cms/merge/candidate_list.html"
    raise_exception = True

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_staff:
            return HttpResponseForbidden("Staff access required.")
        if not getattr(settings, "MERGE_TOOL_FEATURE", False):
            messages.warning(
                request,
                "The merge candidate search is currently disabled.",
            )
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["merge_models"] = self._get_merge_models()
        context["search_url"] = (
            reverse("merge:merge_candidate_search")
            if getattr(settings, "MERGE_TOOL_FEATURE", False)
            else ""
        )
        context["default_threshold"] = 75
        return context

    def _get_merge_models(self) -> list[dict[str, str]]:
        """Return a sorted list of merge-enabled models for the UI selector."""

        if not getattr(settings, "MERGE_TOOL_FEATURE", False):
            return []
        options: list[dict[str, str]] = []
        for model in MERGE_REGISTRY.keys():
            meta = model._meta
            label = f"{meta.app_label}.{meta.model_name}"
            verbose_name = str(getattr(meta, "verbose_name_plural", meta.verbose_name)).title()
            options.append({"label": label, "name": verbose_name})
        options.sort(key=lambda item: item["name"])
        return options


class MergeCandidateAPIView(View):
    """Expose fuzzy merge candidates for staff via a JSON API."""

    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.is_staff:
            return JsonResponse({"detail": "Forbidden"}, status=403)
        if not getattr(settings, "MERGE_TOOL_FEATURE", False):
            return JsonResponse(
                {"detail": "Merge tooling is currently disabled."}, status=503
            )
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        wants_json = self._wants_json(request)
        try:
            model = self._get_model_from_label(request.GET.get("model_label", ""))
        except ValueError as exc:
            import logging
            logging.exception("Invalid model label exception in MergeCandidateAPIView")
            return self._error_response(
                request,
                "Invalid model label.",
                status=400,
                wants_json=wants_json,
            )

        query = (request.GET.get("query") or "").strip()
        if not query:
            return self._error_response(
                request,
                "The `query` parameter is required.",
                status=400,
                wants_json=wants_json,
                model=model,
            )

        threshold = self._parse_threshold(request.GET.get("threshold"))
        if threshold is None:
            return self._error_response(
                request,
                "The `threshold` parameter must be numeric.",
                status=400,
                wants_json=wants_json,
                model=model,
            )

        try:
            fields = self._extract_fields(request, model)
        except ValueError as exc:
            import logging
            logging.exception("Invalid field specification in MergeCandidateAPIView")
            return self._error_response(
                request,
                "Invalid field specification.",
                status=400,
                wants_json=wants_json,
                model=model,
            )

        if not fields:
            return self._error_response(
                request,
                "No fields available for scoring.",
                status=400,
                wants_json=wants_json,
                model=model,
            )

        try:
            queryset = self._build_queryset(request, model)
        except ValueError as exc:
            import logging
            logging.exception("ValueError in MergeCandidateAPIView._build_queryset")
            return self._error_response(
                request,
                "Invalid query for model.",
                status=400,
                wants_json=wants_json,
                model=model,
            )

        try:
            matches = score_candidates(model, query, fields=fields, threshold=threshold, queryset=queryset)
        except RuntimeError as exc:
            import logging
            logging.exception("RuntimeError in MergeCandidateAPIView.score_candidates")
            return self._error_response(
                request,
                "Service temporarily unavailable.",
                status=503,
                wants_json=wants_json,
                model=model,
            )

        page_size, paginator, page_obj = self._paginate(request, matches)

        if paginator is None or page_obj is None:
            payload = {
                "model": f"{model._meta.app_label}.{model._meta.model_name}",
                "query": query,
                "threshold": threshold,
                "page": 1,
                "page_size": page_size,
                "total_results": 0,
                "num_pages": 0,
                "preview_fields": fields,
                "results": [],
            }
            return self._final_response(
                request,
                model,
                payload,
                paginator=None,
                page_obj=None,
                wants_json=wants_json,
            )

        payload = {
            "model": f"{model._meta.app_label}.{model._meta.model_name}",
            "query": query,
            "threshold": threshold,
            "page": page_obj.number,
            "page_size": paginator.per_page,
            "total_results": paginator.count,
            "num_pages": paginator.num_pages,
            "preview_fields": fields,
            "results": [self._serialise_match(match, fields) for match in page_obj.object_list],
        }
        return self._final_response(
            request,
            model,
            payload,
            paginator=paginator,
            page_obj=page_obj,
            wants_json=wants_json,
        )

    def _final_response(
        self,
        request,
        model,
        payload,
        *,
        paginator,
        page_obj,
        wants_json=None,
    ):
        if wants_json is None:
            wants_json = self._wants_json(request)
        if wants_json:
            return JsonResponse(payload)
        context = self._build_template_context(
            request,
            model,
            payload=payload,
            paginator=paginator,
            page_obj=page_obj,
        )
        return render(
            request,
            "admin/cms/merge/search_results.html",
            context,
        )

    def _get_model_from_label(self, label: str):
        if not label:
            raise ValueError("The `model_label` parameter is required.")
        if "." not in label:
            raise ValueError("`model_label` must use the format 'app_label.ModelName'.")
        app_label, model_name = label.split(".", 1)
        try:
            model = apps.get_model(app_label, model_name)
        except LookupError as exc:  # pragma: no cover - defensive guard
            raise ValueError(str(exc)) from exc
        if model is None:
            raise ValueError(f"Unknown model '{label}'.")
        if model not in MERGE_REGISTRY:
            raise ValueError(f"Model '{label}' is not registered for merging.")
        if not issubclass(model, MergeMixin):
            raise ValueError(f"Model '{label}' must inherit from MergeMixin.")
        return model

    def _parse_threshold(self, raw_value: str | None) -> float | None:
        if raw_value in (None, ""):
            return 75.0
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            return None
        return max(0.0, min(value, 100.0))

    def _wants_json(self, request) -> bool:
        format_override = (request.GET.get("format") or "").lower()
        if format_override == "json":
            return True
        if format_override == "html":
            return False
        accept = request.headers.get("Accept", "")
        if "application/json" in accept.lower() and "text/html" not in accept.lower():
            return True
        requested_with = request.headers.get("X-Requested-With", "")
        return requested_with.lower() == "xmlhttprequest"

    def _error_response(
        self,
        request,
        message: str,
        *,
        status: int,
        wants_json: bool | None = None,
        model=None,
    ):
        if wants_json is None:
            wants_json = self._wants_json(request)
        if wants_json:
            return JsonResponse({"detail": message}, status=status)
        context = self._build_template_context(
            request,
            model,
            payload=None,
            paginator=None,
            page_obj=None,
            error=message,
        )
        return render(
            request,
            "admin/cms/merge/search_results.html",
            context,
            status=status,
        )

    def _build_template_context(
        self,
        request,
        model,
        *,
        payload,
        paginator,
        page_obj,
        error: str | None = None,
    ):
        meta = getattr(model, "_meta", None)
        results = []
        preview_fields: list[str] = []
        if payload:
            results = payload.get("results", [])
            preview_fields = payload.get("preview_fields", [])
        try:
            merge_tool_url = reverse("merge:merge_candidates")
        except Exception:  # pragma: no cover - defensive when namespace absent
            merge_tool_url = ""
        return {
            "error": error,
            "payload": payload,
            "results": results,
            "preview_fields": preview_fields,
            "paginator": paginator,
            "page_obj": page_obj,
            "model_meta": meta,
            "model_label": payload["model"] if payload else None,
            "query_params": self._build_query_params(request),
            "merge_tool_url": merge_tool_url,
        }

    def _build_query_params(self, request) -> str:
        params = request.GET.copy()
        if "page" in params:
            params = params.copy()
            params.pop("page")
        encoded = params.urlencode()
        return encoded

    def _extract_fields(self, request, model) -> list[str]:
        explicit_fields: list[str] = []
        raw_multi = request.GET.getlist("fields")
        for value in raw_multi:
            for item in value.split(","):
                candidate = item.strip()
                if candidate:
                    explicit_fields.append(candidate)
        if not explicit_fields and request.GET.get("fields"):
            for item in request.GET["fields"].split(","):
                candidate = item.strip()
                if candidate:
                    explicit_fields.append(candidate)

        if explicit_fields:
            return explicit_fields

        instance = None
        try:
            instance = model()
        except TypeError:
            instance = None

        if isinstance(instance, MergeMixin):
            inferred = list(instance.get_merge_display_fields())
        else:
            inferred = []

        if not inferred:
            inferred = []
            for field in model._meta.concrete_fields:
                if not getattr(field, "editable", False) or field.primary_key:
                    continue
                inferred.append(field.name)
                if len(inferred) >= 5:
                    break

        return inferred

    def _build_queryset(self, request, model):
        queryset = model._default_manager.all()
        filters_payload = request.GET.get("filters")
        filter_kwargs: dict[str, Any] = {}
        if filters_payload:
            try:
                decoded = json.loads(filters_payload)
            except json.JSONDecodeError as exc:
                raise ValueError("`filters` must contain valid JSON.") from exc
            if not isinstance(decoded, dict):
                raise ValueError("`filters` must be a JSON object.")
            filter_kwargs.update(decoded)

        date_field = request.GET.get("date_field")
        if date_field:
            try:
                field = model._meta.get_field(date_field)
            except FieldDoesNotExist as exc:
                raise ValueError(f"Unknown date field '{date_field}'.") from exc
            if not isinstance(field, (models.DateField, models.DateTimeField)):
                raise ValueError(f"Field '{date_field}' is not a date field.")
            after = request.GET.get("date_after")
            before = request.GET.get("date_before")
            if after:
                parsed_after = self._parse_datetime(after, end_of_day=False)
                if parsed_after is None:
                    raise ValueError("`date_after` must be a valid ISO formatted date/time value.")
                filter_kwargs[f"{date_field}__gte"] = parsed_after
            if before:
                parsed_before = self._parse_datetime(before, end_of_day=True)
                if parsed_before is None:
                    raise ValueError("`date_before` must be a valid ISO formatted date/time value.")
                filter_kwargs[f"{date_field}__lte"] = parsed_before

        if filter_kwargs:
            queryset = queryset.filter(**filter_kwargs)
        return queryset

    def _parse_datetime(self, raw_value: str, *, end_of_day: bool) -> datetime | None:
        parsed = parse_datetime(raw_value)
        if parsed is None:
            date_value = parse_date(raw_value)
            if date_value is None:
                return None
            if end_of_day:
                parsed = datetime.combine(date_value, datetime.max.time())
            else:
                parsed = datetime.combine(date_value, datetime.min.time())
        if timezone.is_naive(parsed):
            try:
                parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
            except Exception:  # pragma: no cover - fallback for already aware values
                return parsed
        return parsed

    def _paginate(self, request, matches):
        page_size = self._get_page_size(request)
        if not matches:
            return page_size, None, None

        paginator = Paginator(matches, page_size)
        page_number = self._get_page_number(request)
        try:
            page_obj = paginator.page(page_number)
        except (EmptyPage, PageNotAnInteger):
            page_obj = paginator.page(paginator.num_pages)
        return page_size, paginator, page_obj

    def _get_page_size(self, request) -> int:
        size = self._parse_positive_int(request.GET.get("page_size"), default=25)
        if size is None:
            raise ValueError("`page_size` must be a positive integer.")
        return min(size, 200)

    def _get_page_number(self, request) -> int:
        page_number = self._parse_positive_int(request.GET.get("page"), default=1)
        if page_number is None:
            raise ValueError("`page` must be a positive integer.")
        return page_number

    def _parse_positive_int(self, raw_value: str | None, *, default: int | None) -> int | None:
        if raw_value in (None, ""):
            return default
        try:
            value = int(raw_value)
        except (TypeError, ValueError):
            return None
        if value <= 0:
            return None
        return value

    def _serialise_match(self, match, fields: list[str]) -> dict[str, Any]:
        preview = []
        for field_name in fields:
            value = getattr(match.instance, field_name, "")
            preview.append({"field": field_name, "value": "" if value is None else str(value)})

        return {
            "score": round(match.score, 2),
            "candidate": {
                "pk": match.instance.pk,
                "label": str(match.instance),
            },
            "preview": preview,
        }

class PreparationAccessMixin(UserPassesTestMixin):
    def test_func(self):
        user = self.request.user
        return (
            user.is_superuser or
            user.groups.filter(name__in=["Curators", "Collection Managers"]).exists()
        )

def is_intern(user):
    if not getattr(user, "is_authenticated", False):
        return False
    return user.groups.filter(name="Interns").exists()


def is_qc_expert(user):
    if not getattr(user, "is_authenticated", False):
        return False
    return user.is_superuser or user.groups.filter(
        name__in=["Curators", "Collection Managers"]
    ).exists()


def can_manage_places(user):
    return user.is_superuser or user.groups.filter(name="Collection Managers").exists()


def is_public_user(user):
    """Return whether a signed-in user has public catalogue visibility."""
    return bool(getattr(user, "is_authenticated", False)) and not (
        user.is_superuser or user.groups.filter(
            name__in=["Collection Managers", "Curators"]
        ).exists()
    )


def is_researcher(user):
    """Return whether an administrator assigned the user to Researchers."""
    return bool(getattr(user, "is_authenticated", False)) and (
        user.is_superuser or user.groups.filter(name="Researchers").exists()
    )


def prefetch_accession_related(qs):
    """Prefetch accession row data needed for taxon and element summaries."""
    accession_row_prefetch = Prefetch(
        'accessionrow_set',
        queryset=AccessionRow.objects.select_related('storage').prefetch_related(
            Prefetch(
                'natureofspecimen_set',
                queryset=NatureOfSpecimen.objects.select_related('element')
            ),
            Prefetch(
                'identification_set',
                queryset=Identification.objects.select_related('taxon_record', 'reference').order_by('-date_identified', '-id')
            ),
        )
    )

    return (
        qs.select_related('collection', 'specimen_prefix', 'site')
        .prefetch_related(accession_row_prefetch)
        .distinct()
    )


def attach_accession_summaries(accessions):
    """Attach taxon and element summaries to each accession in the iterable."""
    if accessions is None:
        return

    accession_list = getattr(accessions, 'object_list', accessions)

    for accession in accession_list:
        taxa = set()
        elements = set()

        for row in accession.accessionrow_set.all():
            for identification in row.identification_set.all():
                taxon = (identification.preferred_taxon_name or "").strip()
                if taxon:
                    taxa.add(taxon)
            for specimen in row.natureofspecimen_set.all():
                element = getattr(specimen, 'element', None)
                if element and element.name:
                    elements.add(element.name)

        accession.taxa_list = sorted(taxa)
        accession.element_list = sorted(elements)

def add_fieldslip_to_accession(request, pk):
    """
    Adds an existing FieldSlip to an Accession.
    """
    accession = get_object_or_404(Accession, pk=pk)
    
    if request.method == "POST":
        form = AccessionFieldSlipForm(request.POST)
        if form.is_valid():
            relation = form.save(commit=False)
            relation.accession = accession
            relation.save()
            messages.success(request, "FieldSlip added successfully!")
            return redirect("accession_detail", pk=accession.pk)

    messages.error(request, "Error adding FieldSlip.")
    return redirect("accession_detail", pk=accession.pk)


class AccessionFieldSlipMergeView(LoginRequiredMixin, PermissionRequiredMixin, View):
    permission_required = "cms.can_merge"
    raise_exception = True
    http_method_names = ["post"]

    def get_accession(self, pk: int) -> Accession:
        return get_object_or_404(
            Accession.objects.prefetch_related("fieldslip_links__fieldslip"), pk=pk
        )

    def handle_no_permission(self):
        if self.raise_exception:
            return super().handle_no_permission()
        return redirect("login")

    def post(self, request, pk: int, *args, **kwargs):
        accession = self.get_accession(pk)
        form = FieldSlipMergeForm(request.POST, accession=accession)

        if not form.is_valid():
            for field, errors in form.errors.items():
                for error in errors:
                    label = form.fields.get(field).label if field in form.fields else field
                    messages.error(
                        request,
                        _("%(field)s: %(error)s") % {"field": label, "error": error},
                    )
            return redirect("accession_detail", pk=accession.pk)

        if not getattr(settings, "MERGE_TOOL_FEATURE", False):
            messages.error(
                request,
                _("Field slip merging requires the merge tool to be enabled."),
            )
            return redirect("accession_detail", pk=accession.pk)

        if not request.user.is_staff:
            return HttpResponseForbidden()

        source = form.cleaned_data["source"]
        target = form.cleaned_data["target"]

        cancel_url = reverse("accession_detail", args=[accession.pk])
        selection_url = reverse("merge:merge_field_selection")
        candidates = [str(target.pk), str(source.pk)]
        query = urlencode(
            {
                "model": FieldSlip._meta.label,
                "target": target.pk,
                "candidates": ",".join(candidates),
                "cancel": cancel_url,
            }
        )

        messages.info(
            request,
            _("Select the preferred values to complete the merge."),
        )
        return redirect(f"{selection_url}?{query}")


class AccessionReferenceMergeView(LoginRequiredMixin, PermissionRequiredMixin, View):
    permission_required = "cms.can_merge"
    raise_exception = True
    http_method_names = ["post"]
    template_name = "cms/accession_reference_merge.html"

    def get_accession(self, accession_id: int) -> Accession:
        return get_object_or_404(
            Accession.objects.prefetch_related(
                Prefetch(
                    "accessionreference_set",
                    queryset=AccessionReference.objects.select_related("reference"),
                )
            ),
            pk=accession_id,
        )

    def handle_no_permission(self):
        if self.raise_exception:
            return super().handle_no_permission()
        return redirect("login")

    def _detail_url(self, accession: Accession) -> str:
        return reverse("accession_detail", args=[accession.pk])

    def post(self, request, accession_id: int, *args, **kwargs):
        accession = self.get_accession(accession_id)
        detail_url = f"{self._detail_url(accession)}#accession-reference-merge"

        if not getattr(settings, "MERGE_TOOL_FEATURE", False):
            messages.error(
                request,
                _("Accession reference merging requires the merge tool to be enabled."),
            )
            return redirect(detail_url)

        if not request.user.is_staff:
            return HttpResponseForbidden()

        selection_form = AccessionReferenceMergeSelectionForm(
            accession=accession, data=request.POST
        )
        if not selection_form.is_valid():
            for field, errors in selection_form.errors.items():
                label = selection_form.fields.get(field).label if field in selection_form.fields else field
                for error in errors:
                    messages.error(
                        request,
                        _("%(field)s: %(error)s") % {"field": label, "error": error},
                    )
            return redirect(f"{self._detail_url(accession)}?merge_refs=open#accession-reference-merge")

        selected_ids = selection_form.cleaned_data["selected_ids"]
        target_id = selection_form.cleaned_data["target"]
        stage = (request.POST.get("stage") or "prepare").lower()

        try:
            field_selection_form = build_accession_reference_field_selection_form(
                candidate_ids=selected_ids,
                target_id=target_id,
                data=request.POST if stage == "confirm" else None,
            )
        except ValidationError as exc:
            for message in exc.messages:
                messages.error(request, message)
            return redirect(detail_url)

        selected_candidates = list(
            accession.accessionreference_set.filter(pk__in=selected_ids).select_related("reference")
        )
        selected_candidates.sort(key=lambda ref: selected_ids.index(str(ref.pk)))

        if stage != "confirm" or not field_selection_form.is_valid():
            status = 400 if stage == "confirm" else 200
            return render(
                request,
                self.template_name,
                {
                    "accession": accession,
                    "selected_ids": selected_ids,
                    "selected_candidates": selected_candidates,
                    "target_id": str(target_id),
                    "field_selection_form": field_selection_form,
                    "cancel_url": detail_url,
                },
                status=status,
            )

        target = next((ref for ref in selected_candidates if str(ref.pk) == str(target_id)), None)
        sources = [ref for ref in selected_candidates if str(ref.pk) != str(target_id)]

        if target is None or not sources:
            messages.error(
                request,
                _("Select a valid target and at least one source reference to merge."),
            )
            return redirect(detail_url)

        with transaction.atomic():
            merge_results = merge_accession_reference_candidates(
                target=target,
                sources=sources,
                form=field_selection_form,
                user=request.user,
            )

        messages.success(
            request,
            ngettext(
                "Merged %(count)d reference into %(target)s.",
                "Merged %(count)d references into %(target)s.",
                len(merge_results),
            )
            % {"count": len(merge_results), "target": target},
        )
        return redirect(self._detail_url(accession))


def create_fieldslip_for_accession(request, pk):
    """ Opens a modal for FieldSlip creation and links it to an Accession """
    accession = get_object_or_404(Accession, pk=pk)

    if request.method == "POST":
        form = FieldSlipForm(request.POST)
        if form.is_valid():
            fieldslip = form.save()
            AccessionFieldSlip.objects.create(accession=accession, fieldslip=fieldslip)
            messages.success(request, "New FieldSlip created and linked successfully!")

            # Instead of closing a pop-up window, return a script to close the modal
            return HttpResponse('<script>window.parent.closeModalAndRefresh();</script>')

        else:
            messages.error(request, "There were errors in your submission. Please correct them.")

    else:
        form = FieldSlipForm()

    return render(request, "includes/base_form.html", {
        "form": form,
        "action": request.path,
        "title": "New FieldSlip",
        "submit_label": "Create FieldSlip",
    })

def fieldslip_export(request):
    # Create a CSV response
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="fieldslips.csv"'

    writer = csv.writer(response)
    writer.writerow(['Field Number', 'Discoverer', 'Collector', 'Collection Date', 'Verbatim Locality',
                     'Verbatim Taxon', 'Verbatim Element', 'Verbatim Horizon', 'Aerial Photo'])  # Header row

    for fieldslip in FieldSlip.objects.all():
        writer.writerow([fieldslip.field_number, fieldslip.discoverer, fieldslip.collector,
                         fieldslip.collection_date, fieldslip.verbatim_locality,
                         fieldslip.verbatim_taxon, fieldslip.verbatim_element,
                         fieldslip.verbatim_horizon, fieldslip.aerial_photo.url if fieldslip.aerial_photo else ''])

    return response

def fieldslip_import(request):
    if request.method == 'POST':
        resource = FieldSlipResource()
        dataset = request.FILES['import_file']
        result = resource.import_data(dataset, dry_run=True)  # Perform a dry run

        if not result.has_errors():
            resource.import_data(dataset, dry_run=False)  #  import now
            return redirect('fieldslip_list')  # Redirect after successful import

    return render(request, 'cms/fieldslip_import.html')  # Render the import form

@login_required
def dashboard(request):
    """Landing page that adapts content based on user roles."""
    user = request.user
    context = {}
    has_active_series = False
    role_context_added = False

    if user.groups.filter(name="Preparators").exists():
        my_preparations_qs = Preparation.objects.filter(
            preparator=user
        ).exclude(status=PreparationStatus.COMPLETED)
        my_preparations = my_preparations_qs.order_by("-started_on")[:10]

        priority_threshold = now().date() - timedelta(days=7)
        priority_tasks = (
            my_preparations_qs.filter(started_on__lte=priority_threshold)
            .order_by("-started_on")[:10]
        )

        context.update(
            {
                "is_preparator": True,
                "my_preparations": my_preparations,
                "priority_tasks": priority_tasks,
            }
        )
        role_context_added = True

    if user.groups.filter(name="Curators").exists():
        completed_preparations = (
            Preparation.objects.filter(
                status=PreparationStatus.COMPLETED,
                curator=user,
            )
            .order_by("-completed_on")[:10]
        )

        context.update(
            {
                "is_curator": True,
                "completed_preparations": completed_preparations,
            }
        )
        role_context_added = True

    if user.groups.filter(name="Collection Managers").exists():
        # The Collection Management actions in ``templates/cms/dashboard.html``
        # ("Create single accession" / "Generate batch") rely on this flag to
        # reflect whether the user has an active accession number series.
        has_active_series = AccessionNumberSeries.objects.active_for_user(user).exists()
        unassigned_accessions = (
            Accession.objects.filter(accessioned_by=user)
            .annotate(row_count=Count("accessionrow"))
            .filter(row_count=0)
            .order_by("-created_on")[:10]
        )
        latest_accessions = (
            Accession.objects.filter(
                Q(created_by=user)
                | Q(modified_by=user)
                | Q(accessionrow__created_by=user)
                | Q(accessionrow__modified_by=user)
            )
            .annotate(
                last_activity=Greatest(
                    "modified_on", Max("accessionrow__modified_on")
                )
            )
            .order_by("-last_activity")
            .distinct()[:10]
        )

        context.update(
            {
                "is_collection_manager": True,
                "unassigned_accessions": unassigned_accessions,
                "latest_accessions": latest_accessions,
            }
        )
        role_context_added = True

    context["has_active_series"] = has_active_series

    is_expert_user = is_qc_expert(user)
    if is_expert_user:
        context["is_expert"] = True

    intern_member = is_intern(user)
    if intern_member:
        scanning_utils.auto_complete_scans(
            Scanning.objects.filter(user=user, end_time__isnull=True)
        )
        active_scan_id_subquery = Scanning.objects.filter(
            drawer=OuterRef("pk"), user=user, end_time__isnull=True
        ).values("id")[:1]
        active_scan_start_subquery = Scanning.objects.filter(
            drawer=OuterRef("pk"), user=user, end_time__isnull=True
        ).values("start_time")[:1]
        my_drawers_qs = (
            DrawerRegister.objects.filter(
                scanning_status=DrawerRegister.ScanningStatus.IN_PROGRESS,
                scanning_users=user,
            )
            .annotate(active_scan_id=Subquery(active_scan_id_subquery))
            .annotate(active_scan_start=Subquery(active_scan_start_subquery))
            .order_by("-priority", "code")
        )
        my_drawers = list(my_drawers_qs[:1])

        for drawer in my_drawers:
            drawer.active_scan_start = scanning_utils.to_nairobi(
                getattr(drawer, "active_scan_start", None)
            )

        context.update(
            {
                "is_intern": True,
                "my_drawers": my_drawers,
            }
        )
        role_context_added = True

    qc_sections: list[dict] = []
    section_limit = 10
    base_qc_qs = Media.objects.select_related("accession", "accession_row").annotate(
        comment_count=Count("qc_logs__comments", distinct=True)
    )

    queue_definitions = [
        {
            "key": "pending_expert",
            "label": "Needs expert attention",
            "filters": {"qc_status": Media.QCStatus.PENDING_EXPERT},
            "action_url_name": "media_expert_qc",
            "cta_label": "Open Expert QC",
            "empty_message": "No media awaiting expert review.",
            "list_view_name": "media_qc_pending_expert",
            "roles": {"expert"},
        },
        {
            "key": "pending_intern",
            "label": "Pending intern review",
            "filters": {
                "qc_status": Media.QCStatus.PENDING_INTERN,
                "ocr_status": Media.OCRStatus.COMPLETED,
                "media_location__startswith": "uploads/ocr/",
            },
            "action_url_name": "media_intern_qc",
            "cta_label": "Review",
            "empty_message": "No media awaiting intern review.",
            "list_view_name": "media_qc_pending_intern",
            "roles": {"intern", "expert"},
        },
        {
            "key": "returned",
            "label": "Returned for fixes",
            "filters": {"qc_status": Media.QCStatus.REJECTED},
            "action_url_name": "media_intern_qc",
            "cta_label": "Review fixes",
            "empty_message": "No media returned for fixes.",
            "list_view_name": "media_qc_returned",
            "roles": {"intern", "expert"},
        },
    ]

    def user_has_role(roles: set[str]) -> bool:
        if not roles:
            return True
        return any(
            [
                "expert" in roles and is_expert_user,
                "intern" in roles and intern_member,
            ]
        )

    for definition in queue_definitions:
        roles = definition.get("roles", set())
        if not user_has_role(roles):
            continue

        queryset = base_qc_qs.filter(**definition["filters"]).order_by("-modified_on")
        entries = list(queryset[: section_limit + 1])
        has_more = len(entries) > section_limit
        entries = entries[:section_limit]
        if entries or definition.get("show_when_empty", True):
            qc_sections.append(
                {
                    "key": definition["key"],
                    "label": definition["label"],
                    "entries": entries,
                    "has_more": has_more,
                    "action_url_name": definition["action_url_name"],
                    "cta_label": definition["cta_label"],
                    "empty_message": definition["empty_message"],
                    "view_all_url": reverse(definition["list_view_name"]),
                }
            )

    qc_extra_links: list[dict] = []
    if is_expert_user:
        qc_extra_links.extend(
            [
                {
                    "label": "Media with rearranged rows",
                    "url": reverse("media_qc_rows_rearranged"),
                },
                {
                    "label": "Media with QC comments",
                    "url": reverse("media_qc_with_comments"),
                },
            ]
        )

    context["qc_sections"] = qc_sections
    context["qc_extra_links"] = qc_extra_links

    if not role_context_added and not qc_sections:
        context["no_role"] = True

    return render(request, "cms/dashboard.html", context)


class MediaQCQueueView(LoginRequiredMixin, UserPassesTestMixin, ListView):
    """Base list view for filtered media QC queues."""

    model = Media
    template_name = "cms/qc/media_queue_list.html"
    context_object_name = "media_list"
    paginate_by = 50
    raise_exception = True
    ordering = ("-modified_on", "-pk")
    filters: dict[str, object] = {}
    allowed_roles: set[str] | None = None
    queue_title: str = ""
    queue_description: str | None = None
    queue_action_url_name: str | None = None
    queue_action_label: str = "Open QC"
    queue_empty_message: str = "No media match this queue."
    distinct: bool = True

    def get_filters(self) -> dict[str, object]:
        return dict(self.filters)

    def get_ordering(self):
        return self.ordering

    def test_func(self) -> bool:
        user = self.request.user
        role_checks = {
            "expert": is_qc_expert,
            "intern": is_intern,
        }
        allowed_roles = self.allowed_roles or {"expert"}
        for role in allowed_roles:
            check = role_checks.get(role)
            if check and check(user):
                return True
        return False

    def get_queryset(self):
        queryset = Media.objects.filter(**self.get_filters()).select_related(
            "accession", "accession_row"
        ).annotate(comment_count=Count("qc_logs__comments", distinct=True))

        if self.distinct:
            queryset = queryset.distinct()

        ordering = self.get_ordering()
        if ordering:
            if isinstance(ordering, (list, tuple)):
                queryset = queryset.order_by(*ordering)
            else:
                queryset = queryset.order_by(ordering)

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            {
                "queue_title": self.queue_title,
                "queue_description": self.queue_description,
                "queue_action_url_name": self.queue_action_url_name,
                "queue_action_label": self.queue_action_label,
                "queue_empty_message": self.queue_empty_message,
            }
        )
        return context


class MediaPendingInternQueueView(MediaQCQueueView):
    filters = {
        "qc_status": Media.QCStatus.PENDING_INTERN,
        "ocr_status": Media.OCRStatus.COMPLETED,
        "media_location__startswith": "uploads/ocr/",
    }
    allowed_roles = {"intern", "expert"}
    queue_title = "Pending intern review"
    queue_action_url_name = "media_intern_qc"
    queue_action_label = "Review"
    queue_empty_message = "No media awaiting intern review."


class MediaReturnedForFixesQueueView(MediaQCQueueView):
    filters = {"qc_status": Media.QCStatus.REJECTED}
    allowed_roles = {"intern", "expert"}
    queue_title = "Returned for fixes"
    queue_action_url_name = "media_intern_qc"
    queue_action_label = "Review fixes"
    queue_empty_message = "No media have been returned for fixes."


class MediaNeedsExpertAttentionQueueView(MediaQCQueueView):
    filters = {"qc_status": Media.QCStatus.PENDING_EXPERT}
    allowed_roles = {"expert"}
    queue_title = "Needs expert attention"
    queue_action_url_name = "media_expert_qc"
    queue_action_label = "Open Expert QC"
    queue_empty_message = "No media awaiting expert review."


class MediaRowsRearrangedQueueView(MediaQCQueueView):
    filters = {"rows_rearranged": True}
    allowed_roles = {"expert"}
    queue_title = "Media with rearranged rows"
    queue_description = "Media flagged during QC because the accession rows were rearranged."
    queue_action_url_name = "media_expert_qc"
    queue_action_label = "Open Expert QC"
    queue_empty_message = "No media are currently flagged for row rearrangements."


class MediaWithCommentsQueueView(MediaQCQueueView):
    filters = {"qc_logs__comments__isnull": False}
    allowed_roles = {"expert"}
    queue_title = "Media with QC comments"
    queue_description = "Items that have at least one QC discussion comment."
    queue_action_url_name = "media_expert_qc"
    queue_action_label = "Open Expert QC"
    queue_empty_message = "No media entries have QC comments yet."


class MediaQCHistoryView(LoginRequiredMixin, UserPassesTestMixin, ListView):
    """Display a paginated timeline of media QC activity."""

    model = MediaQCLog
    template_name = "cms/qc/history.html"
    context_object_name = "qc_logs"
    paginate_by = 25
    raise_exception = True
    filter_media: Media | None = None

    def test_func(self) -> bool:
        user = self.request.user
        return user.is_superuser or user.is_staff

    def get_queryset(self):
        queryset = (
            MediaQCLog.objects.select_related("media", "changed_by")
            .prefetch_related(_QC_COMMENT_PREFETCH)
            .order_by("-created_on")
        )
        media_uuid = self.request.GET.get("media")
        self.filter_media = None
        if media_uuid:
            queryset = queryset.filter(media__uuid=media_uuid)
            self.filter_media = Media.objects.filter(uuid=media_uuid).first()
        change_type = self.request.GET.get("change_type", "")
        self.active_change_type = ""
        valid_change_types = {value for value, _ in MediaQCLog.ChangeType.choices}
        if change_type in valid_change_types:
            queryset = queryset.filter(change_type=change_type)
            self.active_change_type = change_type
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["filter_media"] = self.filter_media
        context["page_title"] = _("Media QC history")
        context["active_media"] = self.request.GET.get("media", "")
        context["active_change_type"] = getattr(self, "active_change_type", "")
        context["change_type_choices"] = [
            {"value": "", "label": _("All changes")}
        ] + [
            {"value": value, "label": label}
            for value, label in MediaQCLog.ChangeType.choices
        ]
        return context


def index(request):
    """View function for home page of site."""
    if request.user.is_authenticated:
        return dashboard(request)
    return render(
        request,
        'index.html',
        {
            'record_count': Accession.objects.count(),
        },
    )

def base_generic(request):
    return render(request, 'base_generic.html')

@login_required
@user_passes_test(is_collection_manager)
def fieldslip_create(request):
    if request.method == 'POST':
        form = FieldSlipForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            return redirect('fieldslip_list')  #  to redirect to the list view
    else:
        form = FieldSlipForm()
    return render(request, 'cms/fieldslip_form.html', {'form': form})

@login_required
@user_passes_test(is_collection_manager)
def fieldslip_edit(request, pk):
    fieldslip = get_object_or_404(FieldSlip, pk=pk)
    if request.method == 'POST':
        form = FieldSlipForm(request.POST, request.FILES, instance=fieldslip)
        if form.is_valid():
            form.save()
            return redirect('fieldslip_detail', pk=fieldslip.pk)  # Redirect to the detail view
    else:
        form = FieldSlipForm(instance=fieldslip)
    return render(request, 'cms/fieldslip_form.html', {'form': form})

def reference_create(request):
    if request.method == 'POST':
        form = ReferenceForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            return redirect('reference_list')  #  to redirect to the list view
    else:
        form = ReferenceForm()
    return render(request, 'cms/reference_form.html', {'form': form})


@login_required
@user_passes_test(is_collection_manager)
def locality_create(request):
    if request.method == 'POST':
        form = LocalityForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            return redirect('locality_list')
    else:
        form = LocalityForm()

    return render(request, 'cms/locality_form.html', {'form': form})


def reference_edit(request, pk):

    reference = get_object_or_404(Reference, pk=pk)
    if request.method == 'POST':
        form = ReferenceForm(request.POST, request.FILES, instance=reference)
        if form.is_valid():
            form.save()
            return redirect('reference_detail', pk=reference.pk)  # Redirect to the detail view
    else:
        form = ReferenceForm(instance=reference)
    return render(request, 'cms/reference_form.html', {'form': form})


def locality_edit(request, pk):
    
    locality = get_object_or_404(Locality, pk=pk)
    if request.method == 'POST':
        form = LocalityForm(request.POST, request.FILES, instance=locality)
        if form.is_valid():
            form.save()
            return redirect('locality_detail', pk=locality.pk)  # Redirect to the detail view
    else:
        form = LocalityForm(instance=locality)
    return render(request, 'cms/locality_form.html', {'form': form})


@login_required
@user_passes_test(can_manage_places)
def place_create(request):
    if request.method == 'POST':
        form = PlaceForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('place_list')
    else:
        form = PlaceForm()
    return render(request, 'cms/place_form.html', {'form': form})


@login_required
@user_passes_test(can_manage_places)
def place_edit(request, pk):
    place = get_object_or_404(Place, pk=pk)
    if request.method == 'POST':
        form = PlaceForm(request.POST, instance=place)
        if form.is_valid():
            form.save()
            return redirect('place_detail', pk=place.pk)
    else:
        form = PlaceForm(instance=place)
    return render(request, 'cms/place_form.html', {'form': form})


def _with_fieldslip_sedimentary_related(queryset):
    return queryset.prefetch_related(
        "sedimentary_features",
        "fossil_groups",
        "preservation_states",
        "recommended_methods",
    ).select_related("matrix_grain_size")


def _geometry_map_entry(geometry: Geometry, failures: list[int]) -> dict[str, Any] | None:
    try:
        mapped_geometry = geometry_for_map(geometry.geometry, geometry.srs_epsg)
    except GeometryProjectionError as exc:
        logging.getLogger(__name__).warning("Could not map geometry %s: %s", geometry.pk, exc)
        failures.append(geometry.pk)
        return None
    caption = _("Geometry #%(id)s: %(type)s") % {
        "id": geometry.pk,
        "type": geometry.geometry["type"],
    }
    if geometry.is_main:
        caption += _(" (Main)")
    if geometry.location_certainty:
        caption += _(" | Certainty: %(certainty)s") % {
            "certainty": geometry.get_location_certainty_display(),
        }
    if geometry.georeference_sources:
        caption += _(" | Source: %(source)s") % {
            "source": geometry.georeference_sources,
        }
    if geometry.srs_epsg in ARC1960_EPSGS:
        caption += _(" | EPSG:%(epsg)s; converted for display (approximately 6 m)") % {
            "epsg": geometry.srs_epsg,
        }
        if geometry.geometry["type"] == "Point":
            caption += _(" | Original coordinates: %(coordinates)s") % {
                "coordinates": ", ".join(str(value) for value in geometry.geometry["coordinates"][:2]),
            }
    return {
        "geometry": mapped_geometry,
        "is_main": geometry.is_main,
        "caption": caption,
    }


def _fieldslip_geometry_map_entry(
    fieldslip: FieldSlip, geometry: Geometry, failures: list[int], *, own: bool = False,
) -> dict[str, Any] | None:
    entry = _geometry_map_entry(geometry, failures)
    if entry is None:
        return None
    if not own:
        entry.update(kind="fieldslip", layer="fieldslip")
    entry["caption"] = _("Field Slip %(number)s | %(taxon)s | %(element)s | %(geometry)s") % {
        "number": fieldslip.field_number,
        "taxon": fieldslip.verbatim_taxon,
        "element": fieldslip.verbatim_element,
        "geometry": entry["caption"],
    }
    return entry


def _geographic_geometry_map_entry(
    owner: Locality | Place, geometry: Geometry, kind: str, failures: list[int],
    *, own: bool = False,
) -> dict[str, Any] | None:
    label = {"locality": _("Locality"), "place": _("Place")}[kind]
    entry = _geometry_map_entry(geometry, failures)
    if entry is None:
        return None
    if not own:
        entry.update(kind=kind, layer=kind)
    entry["caption"] = _("%(kind)s %(name)s | %(geometry)s") % {
        "kind": label, "name": owner.name, "geometry": entry["caption"],
    }
    return entry


def _main_geometry_filters(main_only: bool) -> dict[str, Any]:
    return {"is_main": True} if main_only else {}


def _related_geometry_map_entries(
    owners: models.QuerySet, kind: str, failures: list[int], *, main_only: bool = False,
) -> list[dict[str, Any]]:
    extra = _main_geometry_filters(main_only)
    owners = owners.filter(
        geometries__srs_epsg__in=MAP_EPSGS,
        **{f"geometries__{key}": value for key, value in extra.items()},
    ).distinct().prefetch_related(
        Prefetch(
            "geometries",
            queryset=Geometry.objects.filter(srs_epsg__in=MAP_EPSGS, **extra).order_by("-is_main", "pk"),
        )
    )
    return [
        entry
        for owner in owners for geometry in owner.geometries.all()
        if (entry := _geographic_geometry_map_entry(owner, geometry, kind, failures)) is not None
        and (not main_only or _add_map_link(entry, str(owner), reverse(f"{kind}_detail", args=[owner.pk])))
    ]


def _add_map_link(entry: dict[str, Any], label: str, url: str) -> bool:
    entry["links"] = [{"label": label, "url": url}]
    return True


def _related_fieldslip_map_entries(
    slips: models.QuerySet, failures: list[int], *, main_only: bool = False,
) -> list[dict[str, Any]]:
    extra = _main_geometry_filters(main_only)
    slips = slips.filter(
        geometries__srs_epsg__in=MAP_EPSGS,
        **{f"geometries__{key}": value for key, value in extra.items()},
    ).distinct().prefetch_related(
        Prefetch(
            "geometries",
            queryset=Geometry.objects.filter(srs_epsg__in=MAP_EPSGS, **extra).order_by("-is_main", "pk"),
        )
    )
    return [
        entry
        for slip in slips for geometry in slip.geometries.all()
        if (entry := _fieldslip_geometry_map_entry(slip, geometry, failures)) is not None
        and (not main_only or _add_map_link(entry, str(slip), slip.get_absolute_url()))
    ]


def _accession_map_entries(accessions: models.QuerySet, failures: list[int]) -> list[dict[str, Any]]:
    """Group accessions by the main geometry of their Place, else Locality."""
    accessions = list(accessions.select_related("specimen_prefix", "site"))
    owners = {
        Locality: {a.specimen_prefix_id for a in accessions},
        Place: {a.site_id for a in accessions if a.site_id},
    }
    main_geometries: dict[tuple[type, int], Geometry] = {}
    for model, ids in owners.items():
        content_type = ContentType.objects.get_for_model(model)
        for geometry in Geometry.objects.filter(
            content_type=content_type, object_id__in=ids, is_main=True, srs_epsg__in=MAP_EPSGS,
        ):
            main_geometries[(model, geometry.object_id)] = geometry
    groups: dict[tuple[type, int], list[Accession]] = {}
    for accession in accessions:
        for model, owner_id in ((Place, accession.site_id), (Locality, accession.specimen_prefix_id)):
            if owner_id and (model, owner_id) in main_geometries:
                groups.setdefault((model, owner_id), []).append(accession)
                break
    entries = []
    for (model, owner_id), members in groups.items():
        entry = _geometry_map_entry(main_geometries[(model, owner_id)], failures)
        if entry is None:
            continue
        owner = members[0].site if model is Place else members[0].specimen_prefix
        labels = [f"{a.specimen_prefix.abbreviation} {a.specimen_no}" for a in members]
        shown = ", ".join(labels[:10])
        if len(labels) > 10:
            shown += _(" and %(count)s more") % {"count": len(labels) - 10}
        entry.update(
            kind="accession", layer="accession",
            links=[
                {"label": label, "url": accession.get_absolute_url()}
                for label, accession in zip(labels[:10], members)
            ],
            caption=_("Accessions (%(count)s) at %(owner)s | %(labels)s") % {
                "count": len(labels), "owner": owner.name, "labels": shown,
            },
        )
        entries.append(entry)
    return entries


def _geometry_map_layers(
    entries: list[dict[str, Any]], own_label: str | Promise | None, *, accession: bool = False,
) -> list[dict[str, Any]]:
    available = {entry.get("layer", "own") for entry in entries}
    options = [
        ("own", own_label),
        ("locality", _("Localities")),
        ("place", _("Places")),
        ("fieldslip", _("Field Slips")),
        ("accession", _("Accessions")),
    ]
    return [
        {
            "id": layer,
            "label": label,
            "visible": layer == "own" or (
                accession and layer in {"locality", "place", "fieldslip", "accession"}
            ),
        }
        for layer, label in options if layer in available
    ]


class FieldSlipDetailView(LoginRequiredMixin, UserPassesTestMixin, DetailView):
    object: FieldSlip
    model = FieldSlip
    template_name = 'cms/fieldslip_detail.html'
    context_object_name = 'fieldslip'

    def test_func(self):
        return can_view_fieldslips(self.request.user)

    def render_to_response(self, context, **response_kwargs):
        response = super().render_to_response(context, **response_kwargs)
        if context.get("map_geometries"):
            response["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    def get_queryset(self):
        accession_link_prefetch = Prefetch(
            "accession_links",
            queryset=AccessionFieldSlip.objects.select_related("accession"),
        )

        accession_prefetch = Prefetch(
            "accession_links__accession",
            queryset=prefetch_accession_related(Accession.objects.all()),
        )

        queryset = _with_fieldslip_sedimentary_related(super().get_queryset())
        return queryset.prefetch_related(accession_link_prefetch, accession_prefetch)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        user = self.request.user
        can_view_unpublished = user.is_authenticated and (
            user.is_superuser
            or user.groups.filter(name__in=["Collection Managers", "Curators"]).exists()
        )

        accessions = Accession.objects.filter(fieldslip_links__fieldslip=self.object)

        if not can_view_unpublished:
            accessions = accessions.filter(is_published=True)

        accessions = prefetch_accession_related(accessions)
        attach_accession_summaries(accessions)

        context["accessions"] = accessions
        context["can_view_unpublished_accessions"] = can_view_unpublished
        context["show_accession_staff_columns"] = can_view_unpublished
        geometries = list(self.object.geometries.order_by("-is_main", "pk"))
        context["geometries"] = geometries
        context["can_edit_geometry"] = is_collection_manager(user)
        if context["can_edit_geometry"]:
            failures = context["map_projection_errors"] = []
            map_geometries = [
                entry for geometry in geometries if geometry.srs_epsg in MAP_EPSGS
                if (entry := _fieldslip_geometry_map_entry(self.object, geometry, failures, own=True)) is not None
            ]
            linked_owner_ids = list(accessions.values_list("specimen_prefix_id", "site_id"))
            locality_ids = {locality_id for locality_id, _ in linked_owner_ids if locality_id}
            place_ids = {place_id for _, place_id in linked_owner_ids if place_id}
            map_geometries.extend(_related_geometry_map_entries(
                Locality.objects.filter(pk__in=locality_ids), "locality", failures,
            ))
            map_geometries.extend(_related_geometry_map_entries(
                Place.objects.filter(pk__in=place_ids), "place", failures,
            ))
            context["map_geometries"] = map_geometries
            context["map_layers"] = _geometry_map_layers(map_geometries, _("This Field Slip"))

        return context


@login_required
def fieldslip_geometry_detail(request, pk, geometry_id):
    if not can_view_fieldslips(request.user):
        raise PermissionDenied
    fieldslip = get_object_or_404(FieldSlip, pk=pk)
    geometry = get_object_or_404(fieldslip.geometries, pk=geometry_id)
    return render(
        request,
        "cms/fieldslip_geometry_detail.html",
        {
            "fieldslip": fieldslip,
            "geometry": geometry,
            "can_edit_geometry": is_collection_manager(request.user),
        },
    )


@login_required
@user_passes_test(is_collection_manager)
def fieldslip_geometry_edit(request, pk, geometry_id=None):
    fieldslip = get_object_or_404(FieldSlip, pk=pk)
    return _geometry_edit(request, fieldslip, geometry_id)


@login_required
def place_geometry_detail(request, pk, geometry_id):
    place = get_object_or_404(Place, pk=pk)
    geometry = get_object_or_404(place.geometries, pk=geometry_id)
    return render(request, "cms/fieldslip_geometry_detail.html", {
        "place": place,
        "geometry": geometry,
        "can_edit_geometry": can_manage_places(request.user),
    })


@login_required
@user_passes_test(can_manage_places)
def place_geometry_edit(request, pk, geometry_id=None):
    place = get_object_or_404(Place, pk=pk)
    return _geometry_edit(request, place, geometry_id)


@login_required
def locality_geometry_detail(request: HttpRequest, pk: int, geometry_id: int) -> HttpResponse:
    locality = get_object_or_404(Locality, pk=pk)
    geometry = get_object_or_404(locality.geometries, pk=geometry_id)
    return render(request, "cms/fieldslip_geometry_detail.html", {
        "locality": locality,
        "geometry": geometry,
        "can_edit_geometry": is_collection_manager(request.user),
    })


@login_required
@user_passes_test(is_collection_manager)
def locality_geometry_edit(
    request: HttpRequest, pk: int, geometry_id: int | None = None,
) -> HttpResponse:
    locality = get_object_or_404(Locality, pk=pk)
    return _geometry_edit(request, locality, geometry_id)


def _geometry_edit(request: HttpRequest, owner: FieldSlip | Place | Locality, geometry_id: int | None) -> HttpResponse:
    if isinstance(owner, Locality):
        owner_name, detail_route = "locality", "locality_detail"
    elif isinstance(owner, Place):
        owner_name, detail_route = "place", "place_detail"
    else:
        owner_name, detail_route = "fieldslip", "fieldslip_detail"
    geometry = (
        get_object_or_404(owner.geometries, pk=geometry_id)
        if geometry_id is not None
        else Geometry(target=owner)
    )
    initial = (
        {"is_main": not owner.geometries.exists()}
        if geometry_id is None
        else None
    )
    form = GeometryForm(
        request.POST if request.method == "POST" else None,
        instance=geometry,
        initial=initial,
    )
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        warning = saved.map_coverage_warning()
        if warning:
            messages.warning(request, warning)
        return redirect(detail_route, pk=owner.pk)
    response = render(
        request,
        "cms/fieldslip_geometry_form.html",
        {owner_name: owner, "form": form},
    )
    response["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response

class FieldSlipListView(LoginRequiredMixin, UserPassesTestMixin, FilterView):
    model = FieldSlip
    template_name = 'cms/fieldslip_list.html'
    context_object_name = 'fieldslips'
    paginate_by = 10
    filterset_class = FieldSlipFilter

    def get_queryset(self):
        return _with_fieldslip_sedimentary_related(super().get_queryset())

    def test_func(self):
        return can_view_fieldslips(self.request.user)

class MediaLicensingView(TemplateView):
    template_name = "cms/media_licensing.html"


@login_required
def media_qc_preview_image(request, uuid):
    media = get_object_or_404(Media, uuid=uuid)
    try:
        with media.media_location.open("rb") as source:
            image = ImageOps.exif_transpose(Image.open(source))
            image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            if image.mode not in ("RGB", "L"):
                image = image.convert("RGB")
            output = BytesIO()
            image.save(output, format="JPEG", quality=82, optimize=True)
    except (OSError, ValueError):
        return HttpResponse(status=404)
    response = HttpResponse(output.getvalue(), content_type="image/jpeg")
    response["Cache-Control"] = "private, max-age=3600"
    return response


@method_decorator(login_required, name="dispatch")
class AccessionDetailView(DetailView):
    model = Accession
    template_name = 'cms/accession_detail.html'
    context_object_name = 'accession'

    def render_to_response(self, context, **response_kwargs):
        response = super().render_to_response(context, **response_kwargs)
        if context.get("map_geometries"):
            response["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    def get(self, request, *args, **kwargs):
        requested = get_object_or_404(Accession.objects.select_related("merged_into"), pk=kwargs["pk"])
        if requested.merged_into_id:
            return redirect("accession_detail", pk=requested.get_canonical().pk)
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        qs = super().get_queryset().select_related(
            'collection',
            'specimen_prefix',
            'site',
            'accessioned_by',
        )
        user = self.request.user
        if user.is_authenticated and (
            user.is_superuser or
            user.groups.filter(name__in=["Collection Managers", "Curators"]).exists()
        ):
            filtered = qs
        else:
            filtered = qs.filter(is_published=True)

        fieldslip_links = AccessionFieldSlip.objects.select_related("fieldslip")
        if is_collection_manager(user):
            fieldslip_links = fieldslip_links.prefetch_related(
                Prefetch(
                    "fieldslip__geometries",
                    queryset=Geometry.objects.filter(srs_epsg__in=MAP_EPSGS).order_by("-is_main", "pk"),
                )
            )
        return prefetch_accession_related(filtered).prefetch_related(
            Prefetch(
                'fieldslip_links',
                queryset=fieldslip_links,
            ),
            Prefetch(
                'specimen_geologies',
                queryset=SpecimenGeology.objects.select_related(
                    'earliest_geological_context',
                    'latest_geological_context',
                ),
            ),
            Prefetch(
                'comments',
                queryset=Comment.objects.select_related('subject').order_by('-created_on'),
            ),
            Prefetch(
                'accessionreference_set',
                queryset=AccessionReference.objects.select_related('reference'),
            ),
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        accession = self.object
        related_fieldslips = list(accession.fieldslip_links.all())
        references = list(accession.accessionreference_set.all())
        geologies = list(accession.specimen_geologies.all())
        comments = list(accession.comments.all())
        accession_rows = list(accession.accessionrow_set.all())

        map_geometries = []
        failures = context["map_projection_errors"] = []
        for owner, kind in (
            (accession.specimen_prefix, "locality"),
            (accession.site, "place"),
        ):
            if owner is not None:
                for geometry in owner.geometries.filter(srs_epsg__in=MAP_EPSGS).order_by("-is_main", "pk"):
                    entry = _geographic_geometry_map_entry(owner, geometry, kind, failures)
                    if entry is not None:
                        map_geometries.append(entry)
        if is_collection_manager(self.request.user):
            for link in related_fieldslips:
                for geometry in link.fieldslip.geometries.all():
                    entry = _fieldslip_geometry_map_entry(link.fieldslip, geometry, failures)
                    if entry is not None:
                        map_geometries.append(entry)
        context["map_geometries"] = map_geometries
        context["map_layers"] = _geometry_map_layers(map_geometries, None, accession=True)

        (
            first_identifications,
            identification_counts,
            taxonomy_map,
        ) = build_accession_identification_maps(accession_rows)

        context["related_fieldslips"] = related_fieldslips
        context['references'] = references
        context['geologies'] = geologies
        context['comments'] = comments
        # Form for adding existing FieldSlips
        context["add_fieldslip_form"] = AccessionFieldSlipForm()

        # Pass filtered data to template
        context['accession_rows'] = accession_rows
        context['first_identifications'] = first_identifications  # First identifications per accession row
        context['identification_counts'] = identification_counts  # Number of identifications per accession row
        context['taxonomy'] = taxonomy_map  # Maps first identifications to Taxon objects
        context['taxonomy_map'] = taxonomy_map

        can_edit_accession_rows = self.request.user.is_authenticated and (
            self.request.user.is_superuser or is_collection_manager(self.request.user)
        )
        context['can_edit_accession_rows'] = can_edit_accession_rows
        context['specimen_table_empty_colspan'] = 11 if can_edit_accession_rows else 10

        if self.request.user.has_perm("cms.can_merge") and len(related_fieldslips) >= 2:
            context["merge_fieldslip_form"] = FieldSlipMergeForm(accession=accession)

        if self.request.user.has_perm("cms.can_merge") and len(references) >= 2:
            initial_selection = [str(ref.pk) for ref in references[:2]]
            context["reference_merge_form"] = AccessionReferenceMergeSelectionForm(
                accession=accession,
                initial={
                    "selected_ids": initial_selection,
                    "target": initial_selection[0] if initial_selection else None,
                },
            )
            context["reference_merge_open"] = (
                self.request.GET.get("merge_refs") == "open"
            )

        return context

from django.contrib.auth.mixins import LoginRequiredMixin

from django.views.generic import ListView
from django_filters.views import FilterView

@method_decorator(login_required, name="dispatch")
class AccessionListView(FilterView):
    model = Accession
    context_object_name = 'accessions'
    template_name = 'cms/accession_list.html'
    paginate_by = 10
    filterset_class = AccessionFilter

    def get_queryset(self):
        # Merged source accessions remain in the database for URL/QR-code
        # redirects, but must not appear as independent catalogue entries.
        qs = super().get_queryset().filter(merged_into__isnull=True)
        user = self.request.user

        if not (
            user.is_authenticated
            and (
                user.is_superuser
                or user.groups.filter(name__in=["Collection Managers", "Curators"]).exists()
            )
        ):
            qs = qs.filter(is_published=True)

        return prefetch_accession_related(qs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        accessions = context.get('accessions')
        if accessions is not None:
            attach_accession_summaries(accessions)

        return context

class AccessionRowDetailView(DetailView):
    model = AccessionRow
    template_name = 'cms/accession_row_detail.html'
    context_object_name = 'accessionrow'

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related(
                "accession",
                "accession__collection",
                "accession__specimen_prefix",
                "storage",
            )
            .prefetch_related(
                Prefetch(
                    "natureofspecimen_set",
                    queryset=NatureOfSpecimen.objects.select_related("element").order_by("id"),
                ),
                Prefetch(
                    "identification_set",
                    queryset=Identification.objects.select_related("taxon_record", "reference").order_by(
                        "-date_identified",
                        "-created_on",
                    ),
                ),
            )
        )

        user = self.request.user
        if user.is_authenticated and (
            user.is_superuser
            or user.groups.filter(name__in=["Collection Managers", "Curators"]).exists()
        ):
            return qs

        return qs.filter(accession__is_published=True)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['natureofspecimens'] = list(self.object.natureofspecimen_set.all())
        context['identifications'] = sorted(
            self.object.identification_set.all(), key=current_identification_key, reverse=True
        )
        context['can_edit'] = (
            self.request.user.is_superuser or is_collection_manager(self.request.user)
        )
        context['can_manage'] = context['can_edit']
        context['show_inventory_status'] = not is_public_user(self.request.user)
        element_merge_rows = [
            nos for nos in context["natureofspecimens"] if getattr(nos, "element", None)
        ]
        unique_elements = []
        seen = set()
        for specimen in element_merge_rows:
            element = specimen.element
            key = str(element.pk)
            if key in seen:
                continue
            seen.add(key)
            unique_elements.append(element)
        unique_elements.sort(key=lambda el: (el.name or "", el.pk))
        can_merge_elements = (
            self.request.user.has_perm("cms.can_merge")
            and getattr(settings, "MERGE_TOOL_FEATURE", False)
            and len(element_merge_rows) >= 2
        )
        context["element_merge_candidates"] = element_merge_rows if can_merge_elements else []
        context["element_merge_unique_elements"] = unique_elements if can_merge_elements else []
        context["element_merge_open"] = self.request.GET.get("merge_elements") == "open"
        return context


class NatureOfSpecimenDeleteView(LoginRequiredMixin, UserPassesTestMixin, DeleteView):
    model = NatureOfSpecimen
    template_name = "cms/element_confirm_delete.html"
    context_object_name = "specimen"

    def test_func(self):
        user = self.request.user
        return user.is_superuser or is_collection_manager(user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["accession_row"] = self.object.accession_row
        return context

    def delete(self, request, *args, **kwargs):
        response = super().delete(request, *args, **kwargs)
        messages.success(
            request,
            _("Element deleted successfully."),
        )
        return response

    def get_success_url(self):
        return reverse("accessionrow_detail", kwargs={"pk": self.object.accession_row_id})


class BaseAccessionRowPrintView(LoginRequiredMixin, UserPassesTestMixin, DetailView):
    """Render a print-friendly card for a single accession row."""

    model = AccessionRow
    template_name = "cms/accession_row_print.html"
    context_object_name = "accessionrow"
    card_variant = "big"

    def _user_can_edit(self) -> bool:
        user = self.request.user
        return user.is_superuser or is_collection_manager(user)

    def test_func(self):
        return self._user_can_edit()

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related(
                "accession",
                "accession__collection",
                "accession__specimen_prefix",
                "storage",
            )
            .prefetch_related(
                Prefetch(
                    "natureofspecimen_set",
                    queryset=NatureOfSpecimen.objects.select_related("element").order_by("id"),
                ),
                Prefetch(
                    "accession__fieldslip_links",
                    queryset=AccessionFieldSlip.objects.select_related("fieldslip").order_by(
                        "fieldslip__field_number"
                    ),
                ),
                Prefetch(
                    "identification_set",
                    queryset=Identification.objects.select_related("taxon_record", "reference").order_by(
                        "-date_identified",
                        "-created_on",
                    ),
                ),
                Prefetch(
                    "accession__accessionreference_set",
                    queryset=(
                        AccessionReference.objects.select_related("reference")
                        .filter(reference__isnull=False)
                        .order_by("reference__citation")
                    ),
                ),
                Prefetch(
                    "accession__specimen_prefix__places",
                    queryset=Place.objects.select_related("related_place").order_by("name"),
                ),
            )
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        accession = self.object.accession

        (
            first_identifications,
            _identification_counts,
            taxonomy_map,
        ) = build_accession_identification_maps([self.object])

        latest_identification = first_identifications.get(self.object.id)
        taxon_record = latest_identification.taxon_record if latest_identification else None
        resolved_taxon = None
        if latest_identification is not None:
            resolved_taxon = taxonomy_map.get(latest_identification.id)
        if resolved_taxon is None:
            resolved_taxon = taxon_record

        taxonomy_values = {
            "family": getattr(resolved_taxon, "family", "") if resolved_taxon else "",
            "subfamily": getattr(resolved_taxon, "subfamily", "") if resolved_taxon else "",
            "tribe": getattr(resolved_taxon, "tribe", "") if resolved_taxon else "",
            "genus": getattr(resolved_taxon, "genus", "") if resolved_taxon else "",
            "species": getattr(resolved_taxon, "species", "") if resolved_taxon else "",
        }

        has_taxonomy_values = any(
            bool(value and str(value).strip()) for value in taxonomy_values.values()
        )

        nature_of_specimens = self.object.natureofspecimen_set.all()
        specimen_rows = [
            {
                "element": specimen.element.name if specimen.element else specimen.verbatim_element,
                "side": specimen.side,
                "portion": specimen.portion,
                "condition": specimen.condition,
                "fragments": specimen.fragments,
            }
            for specimen in nature_of_specimens
        ]

        locality = accession.specimen_prefix if accession else None
        site = (
            next((place for place in locality.places.all() if place.place_type == PlaceType.SITE), None)
            if locality is not None
            else None
        )

        accession_references = (
            accession.accessionreference_set.all()
            if accession
            else AccessionReference.objects.none()
        )
        reference_entries = [
            {
                "reference": accession_reference.reference,
                "page": accession_reference.page,
                "citation": accession_reference.reference.citation,
            }
            for accession_reference in accession_references
        ]

        qr_target_url = self.request.build_absolute_uri(
            self.object.get_absolute_url()
        )

        context.update(
            {
                "can_edit": self._user_can_edit(),
                "latest_identification": latest_identification,
                "taxonomy_values": taxonomy_values,
                "has_taxonomy_values": has_taxonomy_values,
                "taxonomy_fallback_value": (
                    latest_identification.preferred_taxon_name.strip()
                    if latest_identification
                    and latest_identification.preferred_taxon_name
                    and latest_identification.preferred_taxon_name.strip()
                    else ""
                ),
                "identification_qualifier": (
                    latest_identification.identification_qualifier.strip()
                    if latest_identification
                    and latest_identification.identification_qualifier
                    and latest_identification.identification_qualifier.strip()
                    else ""
                ),
                "specimen_rows": specimen_rows,
                "locality": locality,
                "site": site,
                "reference_entries": reference_entries,
                "card_variant": self.card_variant,
                "is_small_card": self.card_variant == "small",
                "qr_target_url": qr_target_url,
            }
        )

        return context


class AccessionRowPrintView(BaseAccessionRowPrintView):
    """Render the big card printable view for an accession row."""

    card_variant = "big"
    template_name = "cms/accession_row_print.html"


class AccessionRowPrintSmallView(BaseAccessionRowPrintView):
    """Render the small card printable view for an accession row."""

    card_variant = "small"
    template_name = "cms/accession_row_print_small.html"


class AccessionRowUpdateView(LoginRequiredMixin, UserPassesTestMixin, UpdateView):
    model = AccessionRow
    form_class = AccessionRowUpdateForm
    template_name = 'cms/accession_row_form.html'
    context_object_name = 'accessionrow'

    def test_func(self):
        return self.request.user.is_superuser or is_collection_manager(self.request.user)

    def get_success_url(self):
        return self.object.get_absolute_url()

class AccessionWizard(LoginRequiredMixin, CollectionManagerAccessMixin, SessionWizardView):
    file_storage = FileSystemStorage(location=settings.MEDIA_ROOT)
    form_list = [AccessionNumberSelectForm, AccessionForm, SpecimenCompositeForm]
    template_name = 'cms/accession_wizard.html'


    def dispatch(self, request, *args, **kwargs):
        self.active_series = (
            AccessionNumberSeries.objects.active_for_user(request.user).first()
        )

        if not self.active_series:
            messages.error(
                request,
                _("You need an active accession number series to create accessions."),
            )
            return redirect("dashboard")

        return super().dispatch(request, *args, **kwargs)


    def get_form_kwargs(self, step=None):
        kwargs = super().get_form_kwargs(step)
        if step == '0' or step == 0:
            user = self.request.user
            try:
                series = self.active_series
                if series is None:
                    raise AccessionNumberSeries.DoesNotExist
                used = set(
                    Accession.objects.filter(
                        accessioned_by=user,
                        specimen_no__gte=series.start_from,
                        specimen_no__lte=series.end_at
                    ).values_list('specimen_no', flat=True)
                )
                available = [
                    n for n in range(series.start_from, series.end_at + 1)
                    if n not in used
                ][:10]  # Limit to 10 available numbers
            except AccessionNumberSeries.DoesNotExist:
                available = []
            kwargs["available_numbers"] = available
        return kwargs

    def get_form_initial(self, step):
        initial = super().get_form_initial(step) or {}
        # Pass accession_number from step 0 to step 1
        if step == '1':
            step0_data = self.get_cleaned_data_for_step('0') or {}
            if 'accession_number' in step0_data:
                initial['specimen_no'] = step0_data['accession_number']
        # Pass specimen_no from step 1 to step 2 if needed
        if step == '2':
            step1_data = self.get_cleaned_data_for_step('1') or {}
            if 'specimen_no' in step1_data:
                initial['specimen_no'] = step1_data['specimen_no']
        return initial

    def process_step(self, form):
        """
        Save cleaned data for each step in storage.
        """
        step = self.steps.current
        cleaned = {}
        for key, value in form.cleaned_data.items():
            # Store PK for model instances, else value
            if hasattr(value, 'pk'):
                cleaned[key] = value.pk
            else:
                cleaned[key] = value
        self.storage.extra_data[f"step_{step}_data"] = cleaned
        return super().process_step(form)

    def get_form(self, step=None, data=None, files=None):
        """
        Restore initial values for fields from storage if available.
        """
        current_step = step or self.steps.current
        form = super().get_form(step, data, files)
        if str(current_step) == "1" and "specimen_no" in form.fields:
            specimen_field = form.fields["specimen_no"]
            specimen_field.disabled = True
            specimen_field.widget.attrs["readonly"] = "readonly"
            specimen_field.widget.attrs["aria-readonly"] = "true"

        if step and data is None:
            initial = self.get_form_initial(step)
            if initial:
                for key, value in initial.items():
                    if key in form.fields:
                        field = form.fields[key]
                        if isinstance(field, forms.ModelChoiceField):
                            try:
                                form.fields[key].initial = field.queryset.get(pk=value)
                            except field.queryset.model.DoesNotExist:
                                pass
                        else:
                            form.fields[key].initial = value
        return form

    def done(self, form_list, **kwargs):
        """
        Finalize wizard: create Accession, AccessionRow, NatureOfSpecimen, and Identification.
        """
        select_form = form_list[0]
        accession_form = form_list[1]
        specimen_form = form_list[2]
        user = self.request.user
        accession_number = select_form.cleaned_data['accession_number']
        with transaction.atomic():

            accession = accession_form.save(commit=False)
            accession.accessioned_by = user
            accession.specimen_no = accession_number  # <-- Set value from wizard step 1!
            accession.save()
    
            storage = specimen_form.cleaned_data.get('storage')

            row = AccessionRow.objects.create(
                accession=accession,
                storage=storage
            )

            NatureOfSpecimen.objects.create(
                accession_row=row,
                element=specimen_form.cleaned_data['element'],
                side=specimen_form.cleaned_data['side'],
                condition=specimen_form.cleaned_data['condition'],
                fragments=specimen_form.cleaned_data.get('fragments') or 0,
            )

            Identification.objects.create(
                accession_row=row,
                taxon_verbatim=specimen_form.cleaned_data['taxon'],
                identified_by=specimen_form.cleaned_data['identified_by'],
            )

        return redirect('accession_detail', pk=accession.pk)
    
@method_decorator(login_required, name="dispatch")
class ReferenceDetailView(DetailView):
    model = Reference
    template_name = 'cms/reference_detail.html'
    context_object_name = 'reference'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user

        accessions = Accession.objects.filter(accessionreference__reference=self.object)
        if is_public_user(user):
            accessions = accessions.filter(is_published=True)

        accessions = prefetch_accession_related(accessions).order_by(
            "collection__abbreviation",
            "specimen_prefix__abbreviation",
            "specimen_no",
            "instance_number",
        )
        page_obj = Paginator(accessions, 10).get_page(self.request.GET.get("page"))
        accession_page = list(page_obj.object_list)
        attach_accession_summaries(accession_page)

        accession_ids = [accession.pk for accession in accession_page]
        reference_pages = dict(
            AccessionReference.objects.filter(
                reference=self.object,
                accession_id__in=accession_ids,
            ).values_list("accession_id", "page")
        )
        accession_entries = [
            (accession, reference_pages[accession.pk])
            for accession in accession_page
        ]

        if self.object.doi_url:
            context["doi_url"] = self.object.doi_url

        context["reference_documents"] = self.object.documents.all()
        context["accession_entries"] = accession_entries
        context["page_obj"] = page_obj
        context["is_paginated"] = page_obj.paginator.num_pages > 1
        return context

@method_decorator(login_required, name="dispatch")
class ReferenceListView(FilterView):
    model = Reference
    template_name = 'cms/reference_list.html'
    context_object_name = 'references'
    paginate_by = 10
    filterset_class = ReferenceFilter

    ordering_fields = {
        "first_author": "first_author",
        "year": "year",
        "title": "title",
        "accessions": "accession_count",
        "doi": "doi",
    }
    default_order = "first_author"

    def get_queryset(self):
        queryset = super().get_queryset()
        user = self.request.user

        if is_public_user(user):
            queryset = queryset.annotate(
                accession_count=Count(
                    "accessionreference",
                    filter=Q(accessionreference__accession__is_published=True),
                    distinct=True,
                )
            ).filter(accession_count__gt=0)
        else:
            queryset = queryset.annotate(
                accession_count=Count("accessionreference", distinct=True)
            )

        sort_key = self.request.GET.get("sort") or self.default_order
        direction = self.request.GET.get("direction", "asc")

        if sort_key not in self.ordering_fields:
            sort_key = self.default_order
        if direction not in {"asc", "desc"}:
            direction = "asc"

        order_expression = self.ordering_fields[sort_key]
        if direction == "desc":
            order_expression = f"-{order_expression}"

        return queryset.order_by(order_expression, "title")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        sort_key = self.request.GET.get("sort") or self.default_order
        direction = self.request.GET.get("direction", "asc")

        if sort_key not in self.ordering_fields:
            sort_key = self.default_order
        if direction not in {"asc", "desc"}:
            direction = "asc"

        context["current_sort"] = sort_key
        context["current_direction"] = direction
        context["sort_directions"] = {
            field: "desc" if sort_key == field and direction == "asc" else "asc"
            for field in self.ordering_fields
        }
        return context


class AccessionRowQCForm(AccessionRowUpdateForm):
    row_id = forms.CharField(widget=forms.HiddenInput())
    order = forms.IntegerField(widget=forms.HiddenInput())
    storage_datalist_id = "qc-storage-options"

    def __init__(self, *args, **kwargs):
        initial = kwargs.get('initial') or {}
        storage_display = initial.get('storage_display')

        super().__init__(*args, **kwargs)

        suffixes = [('-', '-')] + [
            (suffix, suffix) for suffix in AccessionRow().generate_valid_suffixes()
        ]
        self.fields['specimen_suffix'].choices = suffixes

        original_storage_field = self.fields['storage']
        original_attrs = dict(original_storage_field.widget.attrs)
        original_attrs['list'] = self.storage_datalist_id
        original_attrs.setdefault('autocomplete', 'off')

        storage_initial = storage_display
        if not storage_initial:
            storage_pk = self.initial.get('storage')
            storage_obj = None
            if storage_pk:
                try:
                    storage_obj = Storage.objects.filter(pk=storage_pk).first()
                except (TypeError, ValueError):
                    storage_obj = None
            if storage_obj:
                storage_initial = storage_obj.area
            elif isinstance(storage_pk, str):
                storage_initial = storage_pk

        self.fields['storage'] = forms.CharField(
            label=original_storage_field.label,
            required=False,
            help_text=original_storage_field.help_text,
            max_length=255,
            widget=forms.TextInput(attrs=original_attrs),
        )

        if not self.is_bound:
            if storage_initial:
                self.initial['storage'] = storage_initial
            else:
                self.initial.pop('storage', None)
        self.initial.pop('storage_display', None)

        self.fields['status'].required = False
        self.fields['status'].widget = forms.HiddenInput()
        if not self.initial.get('status'):
            self.initial['status'] = InventoryStatus.UNKNOWN

    def clean_storage(self):
        value = self.cleaned_data.get('storage')
        if isinstance(value, str):
            value = value.strip()
        return value or None

    def _post_clean(self):  # type: ignore[override]
        """Skip model instance assignment so free-form storage strings validate."""
        return None


class HiddenDeleteFormSetMixin:
    def add_fields(self, form, index):
        super().add_fields(form, index)
        if not getattr(self, "can_delete", False):
            return
        delete_field = form.fields.get("DELETE")
        if delete_field is not None:
            delete_field.widget = forms.HiddenInput()
            delete_field.label = ""
            delete_field.help_text = ""


class HiddenDeleteFormSet(HiddenDeleteFormSetMixin, BaseFormSet):
    pass


class AccessionRowIdentificationQCForm(AccessionRowIdentificationForm):
    row_id = forms.CharField(widget=forms.HiddenInput())

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name in (
            'identified_by',
            'reference',
            'taxon',
            'identification_qualifier',
            'verbatim_identification',
            'identification_remarks',
            'date_identified',
        ):
            field = self.fields.get(field_name)
            if field is not None:
                field.required = False


class AccessionRowSpecimenQCForm(AccessionRowSpecimenForm):
    row_id = forms.CharField(widget=forms.HiddenInput())

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name in (
            'element',
            'side',
            'condition',
            'verbatim_element',
            'portion',
            'fragments',
        ):
                field = self.fields.get(field_name)
                if field is not None:
                    field.required = False


AccessionRowFormSet = formset_factory(AccessionRowQCForm, extra=0, can_delete=False)
IdentificationQCFormSet = formset_factory(
    AccessionRowIdentificationQCForm, extra=0, can_delete=True, formset=HiddenDeleteFormSet
)
SpecimenQCFormSet = formset_factory(
    AccessionRowSpecimenQCForm, extra=0, can_delete=True, formset=HiddenDeleteFormSet
)


class AccessionReferenceQCForm(forms.Form):
    ref_id = forms.CharField(required=False, widget=forms.HiddenInput())
    order = forms.IntegerField(required=False, widget=forms.HiddenInput())
    first_author = forms.CharField(label="First author", required=False, max_length=255)
    title = forms.CharField(label="Title", required=False, max_length=255)
    year = forms.CharField(label="Year", required=False, max_length=32)
    page = forms.CharField(label="Page", required=False, max_length=255)


class FieldSlipQCForm(forms.Form):
    slip_id = forms.CharField(widget=forms.HiddenInput())
    order = forms.IntegerField(widget=forms.HiddenInput())
    field_number = forms.CharField(label=_("Field number"), required=False, max_length=255)
    verbatim_event_date = forms.CharField(label=_("Verbatim event date"), required=False, max_length=255)
    collector = forms.CharField(label=_("Collector"), required=False, max_length=255)
    discoverer = forms.CharField(label=_("Discoverer / finder"), required=False, max_length=255)
    verbatim_locality = forms.CharField(
        label=_("Verbatim locality"),
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    verbatim_taxon = forms.CharField(
        label=_("Verbatim taxon"),
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    verbatim_element = forms.CharField(
        label=_("Verbatim element"),
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    fragments = forms.CharField(label=_("Fragments"), required=False, max_length=64)
    horizon_formation = forms.CharField(label=_("Formation"), required=False, max_length=255)
    horizon_member = forms.CharField(label=_("Member"), required=False, max_length=255)
    horizon_bed = forms.CharField(label=_("Bed or horizon"), required=False, max_length=255)
    horizon_chronostratigraphy = forms.CharField(label=_("Chronostratigraphy"), required=False, max_length=255)
    aerial_photo = forms.CharField(label=_("Aerial photo"), required=False, max_length=255)
    verbatim_latitude = forms.CharField(label=_("Verbatim latitude"), required=False, max_length=255)
    verbatim_longitude = forms.CharField(label=_("Verbatim longitude"), required=False, max_length=255)
    verbatim_elevation = forms.CharField(label=_("Verbatim elevation"), required=False, max_length=255)
    sedimentary_features = forms.MultipleChoiceField(label=_("Sedimentary features"), required=False)
    rock_type = forms.MultipleChoiceField(label=_("Rock type selections"), required=False)
    fossil_groups = forms.MultipleChoiceField(label=_("Fossil groups"), required=False)
    preservation_states = forms.MultipleChoiceField(label=_("Preservation states"), required=False)
    recommended_methods = forms.MultipleChoiceField(label=_("Recommended methods"), required=False)
    provenance = forms.MultipleChoiceField(label=_("Provenance selections"), required=False)
    matrix_grain_size = forms.ChoiceField(label=_("Matrix grain size"), required=False)
    collection_position = forms.ChoiceField(label=_("Collection position"), required=False)
    matrix_association = forms.ChoiceField(label=_("Matrix association"), required=False)
    surface_exposure = forms.BooleanField(label=_("Surface exposure"), required=False)
    comment = forms.CharField(label=_("Comment"), required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sedimentary_features"].choices = [
            (item.name, item.name) for item in SedimentaryFeature.objects.order_by("name")
        ]
        self.fields["rock_type"].choices = [
            ("MOLLUSCS WHOLE", "MOLLUSCS WHOLE"),
            ("BROKEN", "BROKEN"),
            ("OSTRACODS", "OSTRACODS"),
            ("FISH", "FISH"),
        ]
        self.fields["fossil_groups"].choices = [
            (item.name, item.name) for item in FossilGroup.objects.order_by("name")
        ]
        self.fields["preservation_states"].choices = [
            (item.name, item.name) for item in PreservationState.objects.order_by("name")
        ]
        self.fields["recommended_methods"].choices = [
            (item.name, item.name) for item in CollectionMethod.objects.order_by("name")
        ]
        self.fields["provenance"].choices = [
            ("IN SITU OR SURFACE", "IN SITU OR SURFACE"),
            ("IN SITU", "IN SITU"),
            ("SURFACE", "SURFACE"),
            ("MATRIX", "MATRIX"),
            ("SURFACE WITH MATRIX", "SURFACE WITH MATRIX"),
            ("SURFACE WITHOUT MATRIX", "SURFACE WITHOUT MATRIX"),
        ]
        self.fields["matrix_grain_size"].choices = [("", "---------")] + [
            (item.name, item.name) for item in GrainSize.objects.order_by("name")
        ]
        self.fields["collection_position"].choices = [("", "---------"), *CollectionPosition.choices]
        self.fields["matrix_association"].choices = [("", "---------"), *MatrixAssociation.choices]


def _split_csv_tokens(raw_value: object) -> list[str]:
    if raw_value in (None, ""):
        return []
    if isinstance(raw_value, (list, tuple)):
        return [str(token).strip() for token in raw_value if str(token).strip()]
    tokens: list[str] = []
    for token in str(raw_value).split(","):
        cleaned = token.strip()
        if cleaned and cleaned not in tokens:
            tokens.append(cleaned)
    return tokens


ReferenceQCFormSet = formset_factory(
    AccessionReferenceQCForm,
    extra=0,
    can_delete=True,
    formset=HiddenDeleteFormSet,
)
FieldSlipQCFormSet = formset_factory(FieldSlipQCForm, extra=0, can_delete=False)


def _form_row_id(form):
    value = form['row_id'].value()
    if value in (None, ''):
        value = form.initial.get('row_id')
    return str(value or '')


def _form_order_value(form):
    value = form['order'].value()
    if value in (None, ''):
        value = form.initial.get('order')
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _ident_payload_has_explicit_fields(entry: dict) -> bool:
    if not isinstance(entry, dict):
        return False
    for value in entry.values():
        if isinstance(value, dict) and 'interpreted' in value:
            return True
    return bool(entry)


def _natures_payload_has_meaningful_data(natures: list[dict]) -> bool:
    for nature in natures or []:
        if not isinstance(nature, dict):
            continue
        for key in (
            'element_name',
            'side',
            'condition',
            'verbatim_element',
            'portion',
            'fragments',
        ):
            interpreted = _interpreted_value(nature.get(key))
            if interpreted not in (None, ''):
                return True
            if key == 'fragments' and interpreted == 0:
                return True
    return False


def _set_interpreted(container: dict, key: str, value):
    existing = container.get(key)
    if not isinstance(existing, dict):
        existing = {}
    new_field = dict(existing)
    if isinstance(value, str):
        value = value.strip() or None
    elif isinstance(value, (date, datetime)):
        value = value.isoformat()
    if value in ('', None):
        new_field['interpreted'] = None
    else:
        new_field['interpreted'] = value
    container[key] = new_field
    return new_field


def _build_row_contexts(row_formset, ident_formset, specimen_formset):
    ident_map: dict[str, list] = {}
    for form in ident_formset.forms:
        row_id = _form_row_id(form)
        if not row_id:
            continue
        ident_map.setdefault(row_id, []).append(form)
    specimen_map: dict[str, list] = {}
    for form in specimen_formset.forms:
        row_id = _form_row_id(form)
        if not row_id:
            continue
        specimen_map.setdefault(row_id, []).append(form)
    contexts = []
    for form in row_formset.forms:
        row_id = _form_row_id(form)
        ident_forms = ident_map.get(row_id, [])
        specimens = specimen_map.get(row_id, [])
        contexts.append(
            {
                'row_form': form,
                'ident_forms': ident_forms,
                'specimen_forms': specimens,
                'row_id': row_id,
                'order': _form_order_value(form),
            }
        )
    contexts.sort(key=lambda item: item['order'])
    return contexts


def _collect_validation_messages(error: ValidationError) -> list[str]:
    if hasattr(error, "message_dict"):
        messages_list: list[str] = []
        for errors in error.message_dict.values():
            messages_list.extend(errors)
        return messages_list
    return list(getattr(error, "messages", [str(error)]))


def _create_qc_comment(media: Media, comment: str | None, user) -> MediaQCComment | None:
    if not comment:
        return None
    log = (
        MediaQCLog.objects.filter(
            media=media, change_type=MediaQCLog.ChangeType.STATUS
        )
        .order_by("-created_on")
        .first()
    )
    if not log:
        return None
    return MediaQCComment.objects.create(log=log, comment=comment, created_by=user)


def _get_qc_comments(media: Media) -> list[MediaQCComment]:
    return list(
        MediaQCComment.objects.filter(log__media=media)
        .select_related("created_by", "log")
        .order_by("created_on")
    )


_QC_COMMENT_PREFETCH = Prefetch(
    "comments",
    queryset=MediaQCComment.objects.select_related("created_by").order_by("created_on"),
)


def _get_qc_history(media: Media, limit: int | None = None) -> list[MediaQCLog]:
    queryset = (
        MediaQCLog.objects.filter(media=media)
        .select_related("changed_by", "media")
        .prefetch_related(_QC_COMMENT_PREFETCH)
        .order_by("-created_on")
    )
    if limit is not None:
        return list(queryset[:limit])
    return list(queryset)


class MediaQCFormManager:
    """Prepare and persist media QC forms shared by intern and expert wizards."""

    @staticmethod
    def _payload_text(payload: object) -> object:
        if isinstance(payload, dict):
            interpreted = payload.get("interpreted")
            if interpreted not in (None, ""):
                return interpreted
            raw = payload.get("raw")
            if raw not in (None, ""):
                return raw
            return None
        return payload

    @classmethod
    def _parse_accession_tokens(cls, accession_payload: dict) -> tuple[str | None, str | None, object | None]:
        collection_value = cls._payload_text(accession_payload.get("collection_abbreviation"))
        prefix_value = cls._payload_text(accession_payload.get("specimen_prefix_abbreviation"))
        specimen_value = cls._payload_text(accession_payload.get("specimen_no"))

        if collection_value and specimen_value and str(collection_value).strip() and str(specimen_value).strip():
            parsed = parse_accession_number(f"{collection_value}-{specimen_value}")
            parsed_collection = parsed.collection_abbreviation
            parsed_prefix = parsed.specimen_prefix
            parsed_no = parsed.specimen_number
            if parsed_collection and not prefix_value:
                collection_value = parsed_collection
            if parsed_prefix and not prefix_value:
                prefix_value = parsed_prefix
            if parsed_no is not None:
                specimen_value = parsed_no

        if prefix_value in (None, "") and collection_value:
            parsed_collection = parse_accession_number(str(collection_value))
            if parsed_collection.collection_abbreviation:
                collection_value = parsed_collection.collection_abbreviation
            if parsed_collection.specimen_prefix:
                prefix_value = parsed_collection.specimen_prefix

        if isinstance(collection_value, str):
            collection_value = collection_value.upper()
        if isinstance(prefix_value, str):
            prefix_value = prefix_value.upper()
        return collection_value, prefix_value, specimen_value

    @staticmethod
    def _rock_type_to_groups(labels: list[str]) -> tuple[list[str], list[str]]:
        fossil_map = {
            "MOLLUSCS WHOLE": "Molluscs",
            "BROKEN": "Molluscs",
            "OSTRACODS": "Ostracods",
            "FISH": "Fish",
        }
        preserve_map = {
            "MOLLUSCS WHOLE": "Whole",
            "BROKEN": "Broken",
        }
        fossil_groups: list[str] = []
        preservation_states: list[str] = []
        for label in labels:
            normalized = str(label or "").strip().upper()
            fossil = fossil_map.get(normalized)
            if fossil and fossil not in fossil_groups:
                fossil_groups.append(fossil)
            state = preserve_map.get(normalized)
            if state and state not in preservation_states:
                preservation_states.append(state)
        return fossil_groups, preservation_states

    @staticmethod
    def _groups_to_rock_type(fossils: list[str], states: list[str]) -> list[str]:
        labels: list[str] = []
        fossil_norm = {str(item).strip().lower() for item in fossils if item}
        state_norm = {str(item).strip().lower() for item in states if item}
        if "molluscs" in fossil_norm and "whole" in state_norm:
            labels.append("MOLLUSCS WHOLE")
        if "molluscs" in fossil_norm and "broken" in state_norm:
            labels.append("BROKEN")
        if "ostracods" in fossil_norm:
            labels.append("OSTRACODS")
        if "fish" in fossil_norm:
            labels.append("FISH")
        return labels

    def __init__(self, request, media: Media):
        self.request = request
        self.media = media

        stored_data = copy.deepcopy(media.ocr_data or {})
        snapshot_source = stored_data.get("_original_snapshot")
        if snapshot_source is None:
            snapshot_source = copy.deepcopy(stored_data)
            stored_data["_original_snapshot"] = copy.deepcopy(snapshot_source)
            media.ocr_data = stored_data
            media.save(update_fields=["ocr_data"])
        self.original_data = copy.deepcopy(snapshot_source)
        self.data = copy.deepcopy(media.ocr_data or stored_data)

        if self.data.get("card_type") == "field_slip" and isinstance(self.data.get("field_slip"), dict):
            accessions = self.data.setdefault("accessions", [])
            if not accessions:
                field_payload = copy.deepcopy(self.data.get("field_slip") or {})
                accession_ident = field_payload.get("accession_identification") or {}
                if not isinstance(accession_ident, dict):
                    accession_ident = {}
                collection_value = accession_ident.get("collection") or {}
                prefix_value = accession_ident.get("locality") or {}
                specimen_value = accession_ident.get("accession_number") or {}
                parsed = parse_accession_number(
                    f"{self._payload_text(collection_value) or ''}-{self._payload_text(specimen_value) or ''}"
                )
                if parsed.collection_abbreviation:
                    collection_value = {"interpreted": parsed.collection_abbreviation}
                if parsed.specimen_prefix and self._payload_text(prefix_value) in (None, ""):
                    prefix_value = {"interpreted": parsed.specimen_prefix}
                if parsed.specimen_number is not None:
                    specimen_value = {"interpreted": parsed.specimen_number}

                accessions.append(
                    {
                        "collection_abbreviation": collection_value,
                        "specimen_prefix_abbreviation": prefix_value,
                        "specimen_no": specimen_value,
                        "field_slips": [field_payload],
                    }
                )
                self.data["accessions"] = accessions
                media.ocr_data = copy.deepcopy(self.data)
                media.save(update_fields=["ocr_data"])

        accessions = self.data.setdefault("accessions", [])
        if not accessions:
            accessions.append({})
        self.accession_payload = accessions[0]
        self.rows_payload = list(self.accession_payload.get("rows") or [])
        self.storage_suggestions = list(
            Storage.objects.order_by("area").values_list("area", flat=True)
        )
        ident_payload = list(self.accession_payload.get("identifications") or [])
        if len(ident_payload) < len(self.rows_payload):
            ident_payload.extend(
                {} for _ in range(len(self.rows_payload) - len(ident_payload))
            )
        propagated_ident_payload: list[dict] = []
        last_ident_snapshot: dict | None = None
        for entry in ident_payload:
            entry = entry or {}
            if _ident_payload_has_meaningful_data(entry):
                last_ident_snapshot = copy.deepcopy(entry)
                propagated_ident_payload.append(entry)
            elif last_ident_snapshot and not _ident_payload_has_explicit_fields(entry):
                propagated_ident_payload.append(copy.deepcopy(last_ident_snapshot))
            else:
                propagated_ident_payload.append(entry)
        ident_payload = propagated_ident_payload
        self.ident_payload = ident_payload
        self.row_initial: list[dict] = []
        self.ident_initial: list[dict] = []
        self.specimen_initial: list[dict] = []
        self.reference_initial: list[dict] = []
        self.fieldslip_initial: list[dict] = []
        self.row_payload_map: dict[str, dict] = {}
        self.ident_payload_map: dict[str, dict] = {}
        self.reference_payload_map: dict[str, dict] = {}
        self.fieldslip_payload_map: dict[str, dict] = {}
        self.original_row_ids: list[str] = []

        last_natures_snapshot: list[dict] = []

        for index, row_payload in enumerate(self.rows_payload):
            row_id = (
                row_payload.get("_row_id")
                or row_payload.get("row_id")
                or f"row-{index}"
            )
            self.original_row_ids.append(row_id)
            self.row_payload_map[row_id] = row_payload
            ident_entry = ident_payload[index] if index < len(ident_payload) else {}
            self.ident_payload_map[row_id] = ident_entry

            suffix = (row_payload.get("specimen_suffix") or {}).get("interpreted") or "-"
            storage_name = (row_payload.get("storage_area") or {}).get("interpreted")
            if storage_name:
                self.storage_suggestions.append(storage_name)
            storage_obj = (
                Storage.objects.filter(area=storage_name).first()
                if storage_name
                else None
            )
            self.row_initial.append(
                {
                    "row_id": row_id,
                    "order": index,
                    "specimen_suffix": suffix,
                    "storage": storage_obj.pk if storage_obj else None,
                    "storage_display": storage_name,
                    "status": InventoryStatus.UNKNOWN,
                }
            )

            ident_data = self.ident_payload_map[row_id]
            identified_by_id = (ident_data.get("identified_by") or {}).get("interpreted")
            identified_by = (
                Person.objects.filter(pk=identified_by_id).first()
                if identified_by_id
                else None
            )
            reference_id = (ident_data.get("reference") or {}).get("interpreted")
            reference_obj = (
                Reference.objects.filter(pk=reference_id).first()
                if reference_id
                else None
            )
            taxon_record_id = (ident_data.get("taxon_record") or {}).get(
                "interpreted"
            )
            taxon_record_obj = (
                Taxon.objects.filter(pk=taxon_record_id).first()
                if taxon_record_id
                else None
            )
            taxon_verbatim = (
                ident_data.get("taxon_verbatim")
                or ident_data.get("taxon")
                or {}
            ).get("interpreted")

            self.ident_initial.append(
                {
                    "row_id": row_id,
                    "taxon_verbatim": taxon_verbatim,
                    "taxon_record": taxon_record_obj.pk if taxon_record_obj else None,
                    "identification_qualifier": (
                        ident_data.get("identification_qualifier") or {}
                    ).get("interpreted"),
                    "verbatim_identification": (
                        ident_data.get("verbatim_identification") or {}
                    ).get("interpreted"),
                    "identification_remarks": (
                        ident_data.get("identification_remarks") or {}
                    ).get("interpreted"),
                    "identified_by": identified_by.pk if identified_by else None,
                    "reference": reference_obj.pk if reference_obj else None,
                    "date_identified": (
                        ident_data.get("date_identified") or {}
                    ).get("interpreted"),
                }
            )

            natures_payload = row_payload.get("natures")
            if not isinstance(natures_payload, list):
                natures_payload = []
            if _natures_payload_has_meaningful_data(natures_payload):
                last_natures_snapshot = copy.deepcopy(natures_payload)
            elif last_natures_snapshot:
                natures_payload = copy.deepcopy(last_natures_snapshot)
                row_payload["natures"] = natures_payload

            for nature in natures_payload or []:
                element_name = (nature.get("element_name") or {}).get("interpreted")
                element_obj = (
                    Element.objects.filter(name=element_name).first()
                    if element_name
                    else None
                )
                self.specimen_initial.append(
                    {
                        "row_id": row_id,
                        "element": element_obj.pk if element_obj else None,
                        "side": (nature.get("side") or {}).get("interpreted"),
                        "condition": (nature.get("condition") or {}).get("interpreted"),
                        "verbatim_element": (
                            nature.get("verbatim_element") or {}
                        ).get("interpreted"),
                        "portion": (nature.get("portion") or {}).get("interpreted"),
                        "fragments": (
                            nature.get("fragments") or {}
                        ).get("interpreted"),
                    }
                )

        references_payload = list(self.accession_payload.get("references") or [])
        for index, reference_payload in enumerate(references_payload):
            ref_id = reference_payload.get("_ref_id") or f"ref-{index}"
            self.reference_payload_map[ref_id] = reference_payload
            self.reference_initial.append(
                {
                    "ref_id": ref_id,
                    "order": index,
                    "first_author": (
                        reference_payload.get("reference_first_author") or {}
                    ).get("interpreted"),
                    "title": (reference_payload.get("reference_title") or {}).get(
                        "interpreted"
                    ),
                    "year": (reference_payload.get("reference_year") or {}).get(
                        "interpreted"
                    ),
                    "page": (reference_payload.get("page") or {}).get("interpreted"),
                }
            )

        field_slips_payload = list(self.accession_payload.get("field_slips") or [])
        for index, field_slip_payload in enumerate(field_slips_payload):
            slip_id = field_slip_payload.get("_field_slip_id") or f"field-slip-{index}"
            self.fieldslip_payload_map[slip_id] = field_slip_payload
            horizon_payload = field_slip_payload.get("verbatim_horizon") or {}
            checkbox_payload = field_slip_payload.get("checkboxes") or {}
            accession_ident_payload = field_slip_payload.get("accession_identification") or {}
            self.fieldslip_initial.append(
                {
                    "slip_id": slip_id,
                    "order": index,
                    "field_number": self._payload_text(
                        field_slip_payload.get("field_number")
                    ),
                    "verbatim_event_date": self._payload_text(
                        field_slip_payload.get("verbatimEventDate")
                    ) or self._payload_text(
                        field_slip_payload.get("collection_date")
                    ),
                    "collector": self._payload_text(
                        field_slip_payload.get("collector")
                    ),
                    "discoverer": self._payload_text(
                        field_slip_payload.get("discoverer")
                    ),
                    "verbatim_locality": self._payload_text(
                        field_slip_payload.get("verbatim_locality")
                    ),
                    "verbatim_taxon": self._payload_text(
                        field_slip_payload.get("verbatim_taxon")
                    ),
                    "verbatim_element": self._payload_text(
                        field_slip_payload.get("verbatim_element")
                    ),
                    "horizon_formation": self._payload_text(
                        horizon_payload.get("formation")
                    ),
                    "horizon_member": self._payload_text(
                        horizon_payload.get("member")
                    ),
                    "horizon_bed": self._payload_text(
                        horizon_payload.get("bed_or_horizon")
                    ) or self._payload_text(field_slip_payload.get("verbatim_horizon")),
                    "horizon_chronostratigraphy": self._payload_text(
                        horizon_payload.get("chronostratigraphy")
                    ),
                    "aerial_photo": self._payload_text(
                        field_slip_payload.get("aerial_photo")
                    ),
                    "verbatim_latitude": self._payload_text(
                        field_slip_payload.get("verbatim_latitude")
                    ),
                    "verbatim_longitude": self._payload_text(
                        field_slip_payload.get("verbatim_longitude")
                    ),
                    "verbatim_elevation": self._payload_text(
                        field_slip_payload.get("verbatim_elevation")
                    ),
                    "fragments": self._payload_text(
                        field_slip_payload.get("fragments")
                    ) or self._payload_text(
                        accession_ident_payload.get("fragments")
                    ),
                    "sedimentary_features": list(checkbox_payload.get("sedimentary_features") or []),
                    "rock_type": list(checkbox_payload.get("rock_type") or []),
                    "fossil_groups": list(checkbox_payload.get("fossil_groups") or self._rock_type_to_groups(checkbox_payload.get("rock_type") or [])[0]),
                    "preservation_states": list(checkbox_payload.get("preservation_states") or self._rock_type_to_groups(checkbox_payload.get("rock_type") or [])[1]),
                    "recommended_methods": list(checkbox_payload.get("recommended_methods") or []),
                    "provenance": list(checkbox_payload.get("provenance") or []),
                    "matrix_grain_size": (checkbox_payload.get("matrix_grain_size") or [None])[0],
                    "collection_position": self._payload_text(
                        field_slip_payload.get("collection_position")
                    ),
                    "matrix_association": self._payload_text(
                        field_slip_payload.get("matrix_association")
                    ),
                    "surface_exposure": self._payload_text(
                        field_slip_payload.get("surface_exposure")
                    ) is True,
                    "comment": self._payload_text(
                        field_slip_payload.get("comment")
                    ),
                }
            )

        self.storage_suggestions = list(
            dict.fromkeys(value for value in self.storage_suggestions if value)
        )

        collection_abbr, prefix_abbr, specimen_no_value = self._parse_accession_tokens(
            self.accession_payload
        )
        collection_obj = (
            Collection.objects.filter(abbreviation=collection_abbr).first()
            if collection_abbr
            else None
        )
        prefix_obj = (
            Locality.objects.filter(abbreviation=prefix_abbr).first()
            if prefix_abbr
            else None
        )
        try:
            specimen_no_initial = int(specimen_no_value)
        except (TypeError, ValueError):
            specimen_no_initial = specimen_no_value
        type_status_initial = self._payload_text(
            self.accession_payload.get("type_status")
        )
        comment_initial = self._payload_text(
            self.accession_payload.get("comment")
        )
        accession_instance = getattr(media, "accession", None) or Accession()
        accessioned_by_user = (
            getattr(getattr(media, "accession", None), "accessioned_by", None)
            or request.user
        )

        self.acc_initial = {
            "collection": collection_obj,
            "specimen_prefix": prefix_obj,
            "specimen_no": specimen_no_initial,
            "site": getattr(accession_instance, "site", None),
            "type_status": type_status_initial,
            "comment": comment_initial,
            "site_area": self._payload_text(self.accession_payload.get("site_area")),
            "accessioned_by": accessioned_by_user,
        }
        self.accession_instance = accession_instance

        self.accession_form: AccessionForm | None = None
        self.row_formset = None
        self.ident_formset = None
        self.specimen_formset = None
        self.reference_formset = None
        self.fieldslip_formset = None
        self.row_contexts: list[dict] = []
        self.last_diff_result: dict[str, object] | None = None

    def build_forms(self) -> None:
        if self.request.method == "POST":
            self.accession_form = AccessionForm(
                self.request.POST,
                prefix="accession",
                instance=self.accession_instance,
                qc_mode=True,
            )
            self.row_formset = AccessionRowFormSet(self.request.POST, prefix="row")
            self.ident_formset = IdentificationQCFormSet(
                self.request.POST, prefix="ident"
            )
            self.specimen_formset = SpecimenQCFormSet(
                self.request.POST, prefix="specimen"
            )
            self.reference_formset = ReferenceQCFormSet(
                self.request.POST, prefix="reference"
            )
            self.fieldslip_formset = FieldSlipQCFormSet(
                self.request.POST, prefix="fieldslip"
            )
        else:
            self.accession_form = AccessionForm(
                prefix="accession",
                instance=self.accession_instance,
                initial=self.acc_initial,
                qc_mode=True,
            )
            self.row_formset = AccessionRowFormSet(
                prefix="row", initial=self.row_initial
            )
            self.ident_formset = IdentificationQCFormSet(
                prefix="ident", initial=self.ident_initial
            )
            self.specimen_formset = SpecimenQCFormSet(
                prefix="specimen", initial=self.specimen_initial
            )
            self.reference_formset = ReferenceQCFormSet(
                prefix="reference", initial=self.reference_initial
            )
            self.fieldslip_formset = FieldSlipQCFormSet(
                prefix="fieldslip", initial=self.fieldslip_initial
            )

        comment_field = self.accession_form.fields.get("comment")
        if comment_field is not None:
            comment_field.widget.attrs.setdefault("rows", 2)

        for form in self.ident_formset:
            remarks_field = form.fields.get("identification_remarks")
            if remarks_field is not None:
                remarks_field.widget.attrs.setdefault("rows", 2)

        self.row_contexts = _build_row_contexts(
            self.row_formset, self.ident_formset, self.specimen_formset
        )

    def forms_valid(self) -> bool:
        return (
            self.accession_form.is_valid()
            and self.row_formset.is_valid()
            and self.ident_formset.is_valid()
            and self.specimen_formset.is_valid()
            and self.reference_formset.is_valid()
            and self.fieldslip_formset.is_valid()
        )

    def save(self) -> dict[str, object]:
        cleaned_rows = []
        for form in self.row_formset:
            cleaned = form.cleaned_data
            if not cleaned:
                continue
            row_id = cleaned.get("row_id") or form.initial.get("row_id")
            if not row_id:
                continue
            try:
                order_value = int(cleaned.get("order"))
            except (TypeError, ValueError):
                order_value = len(cleaned_rows)
            storage_value = cleaned.get("storage")
            if isinstance(storage_value, str):
                storage_value = storage_value.strip()
            elif storage_value is not None and hasattr(storage_value, "area"):
                storage_value = storage_value.area
            if storage_value == "":
                storage_value = None
            cleaned_rows.append(
                {
                    "row_id": row_id,
                    "order": order_value,
                    "specimen_suffix": cleaned.get("specimen_suffix") or "-",
                    "storage": storage_value,
                    "status": cleaned.get("status"),
                }
            )

        ident_clean_map: dict[str, dict] = {}
        for form in self.ident_formset:
            cleaned = form.cleaned_data
            if not cleaned:
                continue
            if cleaned.get('DELETE'):
                continue
            row_id = cleaned.get("row_id")
            if not row_id:
                continue
            ident_clean_map[row_id] = cleaned

        specimen_clean_map: dict[str, list[dict]] = {}
        for form in self.specimen_formset:
            cleaned = form.cleaned_data
            if not cleaned:
                continue
            if cleaned.get('DELETE'):
                continue
            row_id = cleaned.get("row_id")
            if not row_id:
                continue
            element_obj = cleaned.get("element")
            if not element_obj and not any(
                cleaned.get(field)
                for field in (
                    "side",
                    "condition",
                    "verbatim_element",
                    "portion",
                    "fragments",
                )
            ):
                continue
            specimen_clean_map.setdefault(row_id, []).append(cleaned)

        reference_entries: list[dict] = []
        for form in self.reference_formset:
            cleaned = form.cleaned_data
            if not cleaned:
                continue
            if cleaned.get("DELETE"):
                continue

            def _normalize(value):
                if isinstance(value, str):
                    value = value.strip()
                return value or None

            first_author = _normalize(cleaned.get("first_author"))
            title = _normalize(cleaned.get("title"))
            year = _normalize(cleaned.get("year"))
            page = _normalize(cleaned.get("page"))

            if not any((first_author, title, year, page)):
                continue

            ref_id = _normalize(cleaned.get("ref_id")) or _normalize(
                form.initial.get("ref_id")
            )
            if not ref_id:
                ref_id = f"ref-{len(reference_entries)}"
            try:
                order_value = int(cleaned.get("order"))
            except (TypeError, ValueError):
                order_value = len(reference_entries)
            reference_entries.append(
                {
                    "ref_id": ref_id,
                    "order": order_value,
                    "first_author": first_author,
                    "title": title,
                    "year": year,
                    "page": page,
                }
            )

        fieldslip_entries: list[dict] = []
        for form in self.fieldslip_formset:
            cleaned = form.cleaned_data
            if not cleaned:
                continue
            slip_id = (
                cleaned.get("slip_id")
                or form.initial.get("slip_id")
                or f"field-slip-{len(fieldslip_entries)}"
            )
            try:
                order_value = int(cleaned.get("order"))
            except (TypeError, ValueError):
                order_value = len(fieldslip_entries)
            provenance_values = _split_csv_tokens(cleaned.get("provenance"))
            collection_position_value = cleaned.get("collection_position")
            surface_exposure_value = bool(cleaned.get("surface_exposure"))
            if "SURFACE" in {item.upper() for item in provenance_values} and not collection_position_value:
                collection_position_value = CollectionPosition.EX_SITU
                surface_exposure_value = True

            fieldslip_entries.append(
                {
                    "slip_id": slip_id,
                    "order": order_value,
                    "field_number": cleaned.get("field_number"),
                    "verbatim_event_date": cleaned.get("verbatim_event_date"),
                    "collector": cleaned.get("collector"),
                    "discoverer": cleaned.get("discoverer"),
                    "verbatim_locality": cleaned.get("verbatim_locality"),
                    "verbatim_taxon": cleaned.get("verbatim_taxon"),
                    "verbatim_element": cleaned.get("verbatim_element"),
                    "fragments": normalize_fragments_value(cleaned.get("fragments")),
                    "horizon_formation": cleaned.get("horizon_formation"),
                    "horizon_member": cleaned.get("horizon_member"),
                    "horizon_bed": cleaned.get("horizon_bed"),
                    "horizon_chronostratigraphy": cleaned.get(
                        "horizon_chronostratigraphy"
                    ),
                    "aerial_photo": cleaned.get("aerial_photo"),
                    "verbatim_latitude": cleaned.get("verbatim_latitude"),
                    "verbatim_longitude": cleaned.get("verbatim_longitude"),
                    "verbatim_elevation": cleaned.get("verbatim_elevation"),
                    "sedimentary_features": _split_csv_tokens(cleaned.get("sedimentary_features")),
                    "rock_type": _split_csv_tokens(cleaned.get("rock_type")),
                    "fossil_groups": _split_csv_tokens(cleaned.get("fossil_groups")),
                    "preservation_states": _split_csv_tokens(cleaned.get("preservation_states")),
                    "recommended_methods": _split_csv_tokens(cleaned.get("recommended_methods")),
                    "provenance": provenance_values,
                    "matrix_grain_size": _split_csv_tokens(cleaned.get("matrix_grain_size")),
                    "collection_position": collection_position_value,
                    "matrix_association": cleaned.get("matrix_association"),
                    "surface_exposure": surface_exposure_value,
                    "comment": cleaned.get("comment"),
                }
            )

        sorted_rows = sorted(cleaned_rows, key=lambda item: item["order"])
        existing_new_order = [
            entry["row_id"]
            for entry in sorted_rows
            if entry["row_id"] in self.row_payload_map
        ]
        rows_rearranged = existing_new_order != self.original_row_ids[: len(existing_new_order)]

        sorted_references = sorted(reference_entries, key=lambda item: item["order"])
        sorted_fieldslips = sorted(fieldslip_entries, key=lambda item: item["order"])

        cleaned_accession = self.accession_form.cleaned_data
        collection_obj = cleaned_accession.get("collection")
        prefix_obj = cleaned_accession.get("specimen_prefix")
        specimen_no_cleaned = cleaned_accession.get("specimen_no")
        type_status_cleaned = cleaned_accession.get("type_status")
        comment_cleaned = cleaned_accession.get("comment")
        site_area_cleaned = cleaned_accession.get("site_area")

        storage_cache: dict[str, Storage] = {}

        diff_result: dict[str, object] = {
            "field_diffs": [],
            "rows_reordered": rows_rearranged,
            "count_diffs": [],
            "warnings": [],
        }

        with transaction.atomic():
            _set_interpreted(
                self.accession_payload,
                "collection_abbreviation",
                collection_obj.abbreviation if collection_obj else None,
            )
            _set_interpreted(
                self.accession_payload,
                "specimen_prefix_abbreviation",
                prefix_obj.abbreviation if prefix_obj else None,
            )
            _set_interpreted(
                self.accession_payload,
                "specimen_no",
                specimen_no_cleaned,
            )
            _set_interpreted(
                self.accession_payload,
                "type_status",
                type_status_cleaned,
            )
            _set_interpreted(
                self.accession_payload,
                "comment",
                comment_cleaned,
            )
            _set_interpreted(
                self.accession_payload,
                "site_area",
                site_area_cleaned,
            )

            updated_rows = []
            updated_identifications = []
            for entry in sorted_rows:
                row_id = entry["row_id"]
                original_row = copy.deepcopy(self.row_payload_map.get(row_id, {}))
                _set_interpreted(
                    original_row,
                    "specimen_suffix",
                    entry["specimen_suffix"],
                )
                storage_value = entry["storage"]
                storage_name = None
                if isinstance(storage_value, str) and storage_value:
                    cache_key = storage_value.lower()
                    storage_obj = storage_cache.get(cache_key)
                    if storage_obj is None:
                        storage_obj = Storage.objects.filter(
                            area__iexact=storage_value
                        ).first()
                        if storage_obj is None:
                            storage_obj = Storage.objects.create(area=storage_value)
                        storage_cache[cache_key] = storage_obj
                    storage_name = storage_obj.area
                elif isinstance(storage_value, Storage):
                    storage_name = storage_value.area
                _set_interpreted(original_row, "storage_area", storage_name)

                original_natures = original_row.get("natures") or []
                new_natures = []
                specimens = specimen_clean_map.get(row_id, [])
                for index, specimen_data in enumerate(specimens):
                    original_nature = (
                        copy.deepcopy(original_natures[index])
                        if index < len(original_natures)
                        else {}
                    )
                    element_obj = specimen_data.get("element")
                    element_name = element_obj.name if element_obj else None
                    _set_interpreted(original_nature, "element_name", element_name)
                    _set_interpreted(
                        original_nature,
                        "side",
                        specimen_data.get("side"),
                    )
                    _set_interpreted(
                        original_nature,
                        "condition",
                        specimen_data.get("condition"),
                    )
                    _set_interpreted(
                        original_nature,
                        "verbatim_element",
                        specimen_data.get("verbatim_element"),
                    )
                    _set_interpreted(
                        original_nature,
                        "portion",
                        specimen_data.get("portion"),
                    )
                    _set_interpreted(
                        original_nature,
                        "fragments",
                        specimen_data.get("fragments"),
                    )
                    new_natures.append(original_nature)
                original_row["natures"] = new_natures
                updated_rows.append(original_row)

                ident_cleaned = ident_clean_map.get(row_id, {})
                original_ident = copy.deepcopy(
                    self.ident_payload_map.get(row_id, {})
                )
                _set_interpreted(
                    original_ident,
                    "taxon_verbatim",
                    ident_cleaned.get("taxon_verbatim"),
                )
                _set_interpreted(
                    original_ident,
                    "taxon",
                    ident_cleaned.get("taxon_verbatim"),
                )
                taxon_record_obj = ident_cleaned.get("taxon_record")
                _set_interpreted(
                    original_ident,
                    "taxon_record",
                    taxon_record_obj.pk if taxon_record_obj else None,
                )
                _set_interpreted(
                    original_ident,
                    "identification_qualifier",
                    ident_cleaned.get("identification_qualifier"),
                )
                _set_interpreted(
                    original_ident,
                    "verbatim_identification",
                    ident_cleaned.get("verbatim_identification"),
                )
                _set_interpreted(
                    original_ident,
                    "identification_remarks",
                    ident_cleaned.get("identification_remarks"),
                )
                identified_by_obj = ident_cleaned.get("identified_by")
                _set_interpreted(
                    original_ident,
                    "identified_by",
                    identified_by_obj.pk if identified_by_obj else None,
                )
                reference_obj = ident_cleaned.get("reference")
                _set_interpreted(
                    original_ident,
                    "reference",
                    reference_obj.pk if reference_obj else None,
                )
                _set_interpreted(
                    original_ident,
                    "date_identified",
                    ident_cleaned.get("date_identified"),
                )
                updated_identifications.append(original_ident)

            self.accession_payload["rows"] = updated_rows
            self.accession_payload["identifications"] = updated_identifications

            updated_references = []
            for entry in sorted_references:
                ref_id = entry["ref_id"]
                original_reference = copy.deepcopy(
                    self.reference_payload_map.get(ref_id, {})
                )
                _set_interpreted(
                    original_reference,
                    "reference_first_author",
                    entry.get("first_author"),
                )
                _set_interpreted(
                    original_reference,
                    "reference_title",
                    entry.get("title"),
                )
                _set_interpreted(
                    original_reference,
                    "reference_year",
                    entry.get("year"),
                )
                _set_interpreted(original_reference, "page", entry.get("page"))
                updated_references.append(original_reference)

            self.accession_payload["references"] = updated_references

            updated_field_slips = []
            for entry in sorted_fieldslips:
                slip_id = entry["slip_id"]
                original_field_slip = copy.deepcopy(
                    self.fieldslip_payload_map.get(slip_id, {})
                )
                _set_interpreted(
                    original_field_slip,
                    "field_number",
                    entry.get("field_number"),
                )
                _set_interpreted(
                    original_field_slip,
                    "verbatimEventDate",
                    entry.get("verbatim_event_date"),
                )
                _set_interpreted(
                    original_field_slip,
                    "collector",
                    entry.get("collector"),
                )
                _set_interpreted(
                    original_field_slip,
                    "discoverer",
                    entry.get("discoverer"),
                )
                _set_interpreted(
                    original_field_slip,
                    "verbatim_locality",
                    entry.get("verbatim_locality"),
                )
                _set_interpreted(
                    original_field_slip,
                    "verbatim_taxon",
                    entry.get("verbatim_taxon"),
                )
                _set_interpreted(
                    original_field_slip,
                    "verbatim_element",
                    entry.get("verbatim_element"),
                )
                horizon_payload = original_field_slip.get("verbatim_horizon") or {}
                horizon_payload = copy.deepcopy(horizon_payload)
                _set_interpreted(
                    horizon_payload,
                    "formation",
                    entry.get("horizon_formation"),
                )
                _set_interpreted(
                    horizon_payload,
                    "member",
                    entry.get("horizon_member"),
                )
                _set_interpreted(
                    horizon_payload,
                    "bed_or_horizon",
                    entry.get("horizon_bed"),
                )
                _set_interpreted(
                    horizon_payload,
                    "chronostratigraphy",
                    entry.get("horizon_chronostratigraphy"),
                )
                original_field_slip["verbatim_horizon"] = horizon_payload
                _set_interpreted(
                    original_field_slip,
                    "aerial_photo",
                    entry.get("aerial_photo"),
                )
                _set_interpreted(
                    original_field_slip,
                    "verbatim_latitude",
                    entry.get("verbatim_latitude"),
                )
                _set_interpreted(
                    original_field_slip,
                    "verbatim_longitude",
                    entry.get("verbatim_longitude"),
                )
                _set_interpreted(
                    original_field_slip,
                    "verbatim_elevation",
                    entry.get("verbatim_elevation"),
                )
                _set_interpreted(
                    original_field_slip,
                    "fragments",
                    entry.get("fragments"),
                )
                checkbox_payload = copy.deepcopy(original_field_slip.get("checkboxes") or {})
                checkbox_payload["sedimentary_features"] = entry.get("sedimentary_features") or []
                checkbox_payload["fossil_groups"] = entry.get("fossil_groups") or []
                checkbox_payload["preservation_states"] = entry.get("preservation_states") or []
                derived_rock_type = self._groups_to_rock_type(
                    entry.get("fossil_groups") or [],
                    entry.get("preservation_states") or [],
                )
                checkbox_payload["rock_type"] = entry.get("rock_type") or derived_rock_type
                checkbox_payload["recommended_methods"] = entry.get("recommended_methods") or []
                checkbox_payload["provenance"] = entry.get("provenance") or []
                checkbox_payload["matrix_grain_size"] = entry.get("matrix_grain_size") or []
                original_field_slip["checkboxes"] = checkbox_payload
                _set_interpreted(
                    original_field_slip,
                    "collection_position",
                    entry.get("collection_position"),
                )
                _set_interpreted(
                    original_field_slip,
                    "matrix_association",
                    entry.get("matrix_association"),
                )
                _set_interpreted(
                    original_field_slip,
                    "surface_exposure",
                    entry.get("surface_exposure"),
                )
                _set_interpreted(
                    original_field_slip,
                    "comment",
                    entry.get("comment"),
                )
                horizon_text = " | ".join(
                    part
                    for part in [
                        entry.get("horizon_formation"),
                        entry.get("horizon_member"),
                        entry.get("horizon_bed"),
                        entry.get("horizon_chronostratigraphy"),
                    ]
                    if part not in (None, "")
                )
                _set_interpreted(
                    original_field_slip,
                    "verbatim_horizon",
                    horizon_text or None,
                )
                updated_field_slips.append(original_field_slip)

            self.accession_payload["field_slips"] = updated_field_slips
            self.data["accessions"][0] = self.accession_payload
            if self.data.get("card_type") == "field_slip" and updated_field_slips:
                self.data["field_slip"] = copy.deepcopy(updated_field_slips[0])
                accession_ident = self.data["field_slip"].setdefault("accession_identification", {})
                _set_interpreted(
                    accession_ident,
                    "collection",
                    self._payload_text(self.accession_payload.get("collection_abbreviation")),
                )
                _set_interpreted(
                    accession_ident,
                    "locality",
                    self._payload_text(self.accession_payload.get("specimen_prefix_abbreviation")),
                )
                _set_interpreted(
                    accession_ident,
                    "accession_number",
                    self._payload_text(self.accession_payload.get("specimen_no")),
                )

            diff_result = diff_media_payload(
                self.original_data,
                self.data,
                rows_reordered=rows_rearranged,
            )

            self.media.ocr_data = self.data
            self.media.rows_rearranged = rows_rearranged
            self.media.save(update_fields=["ocr_data", "rows_rearranged"])

        field_diffs = diff_result.get("field_diffs", [])
        for path, old_val, new_val in field_diffs:
            if not path:
                continue
            MediaQCLog.objects.create(
                media=self.media,
                change_type=MediaQCLog.ChangeType.OCR_DATA,
                field_name=path,
                old_value={"value": old_val},
                new_value={"value": new_val},
                changed_by=self.request.user,
            )

        self.last_diff_result = diff_result
        return diff_result

@login_required
def MediaInternQCWizard(request, pk):
    media = get_object_or_404(Media, uuid=pk)

    user = request.user
    is_intern_user = is_intern(user)
    is_expert_user = is_qc_expert(user)

    if not (is_intern_user or is_expert_user):
        return HttpResponseForbidden("Intern or expert access required.")

    manager = MediaQCFormManager(request, media)
    manager.build_forms()

    qc_comments = _get_qc_comments(media)
    latest_qc_comment = qc_comments[-1] if qc_comments else None

    qc_comment = ""
    action = "forward_expert"
    acknowledged_warnings: set[str] = set()
    diff_result: dict[str, object] | None = None
    warnings_map: dict[str, dict[str, object]] = {}
    conflict_details = (
        describe_accession_conflicts(media) if is_expert_user else []
    )
    selected_resolution: dict[str, dict[str, object]] = {}

    if request.method == "POST":
        if is_expert_user:
            qc_comment = (request.POST.get("qc_comment") or "").strip()
            action = request.POST.get("action") or "save"
            acknowledged_warnings = {
                value
                for value in request.POST.getlist("acknowledge_warnings")
                if value
            }
        else:
            action = request.POST.get("action") or "forward_expert"

        if manager.forms_valid():
            try:
                diff_result = manager.save()
            except ValidationError as exc:
                for message in _collect_validation_messages(exc):
                    manager.accession_form.add_error(None, message)
                    messages.error(request, message)
            else:
                if is_expert_user:
                    conflict_details = describe_accession_conflicts(media)
                    resolution_map: dict[str, dict[str, object]] = {}
                    missing_resolutions: list[str] = []

                    if action == "approve" and conflict_details:
                        (
                            resolution_map,
                            missing_resolutions,
                        ) = _parse_conflict_resolution(request.POST, conflict_details)
                        selected_resolution = resolution_map

                    if diff_result:
                        warnings_map = {
                            warning.get("code"): warning
                            for warning in diff_result.get("warnings", [])
                            if warning.get("code")
                        }
                    else:
                        warnings_map = {}

                    if action == "approve":
                        processed = (
                            (media.ocr_data or {}).get("_processed_accessions") or []
                        )
                        if media.accession_id or processed:
                            message = (
                                "This media already has linked accessions and cannot be "
                                "approved again."
                            )
                            manager.accession_form.add_error(None, message)
                            messages.error(request, message)
                        elif missing_resolutions:
                            for key in missing_resolutions:
                                message = (
                                    "Select how to handle the existing accession "
                                    f"{key} before approving."
                                )
                                manager.accession_form.add_error(None, message)
                                messages.error(request, message)
                        else:
                            unresolved_warnings = [
                                warning
                                for code, warning in warnings_map.items()
                                if code not in acknowledged_warnings
                            ]
                            if unresolved_warnings:
                                for warning in unresolved_warnings:
                                    message = warning.get("message") or (
                                        "Review and acknowledge outstanding QC warnings "
                                        "before approving."
                                    )
                                    manager.accession_form.add_error(None, message)
                                    messages.error(request, message)
                            else:
                                try:
                                    with transaction.atomic():
                                        media.transition_qc(
                                            Media.QCStatus.APPROVED,
                                            user=user,
                                            note=qc_comment or None,
                                            resolution=resolution_map or None,
                                        )
                                except ValidationError as exc:
                                    for message in _collect_validation_messages(exc):
                                        manager.accession_form.add_error(None, message)
                                        messages.error(request, message)
                                    conflict_details = describe_accession_conflicts(media)
                                    selected_resolution = resolution_map
                                except Exception as exc:
                                    message = f"Importer error: {exc}"
                                    manager.accession_form.add_error(None, message)
                                    messages.error(request, message)
                                    conflict_details = describe_accession_conflicts(media)
                                    selected_resolution = resolution_map
                                else:
                                    media.refresh_from_db()
                                    for code in acknowledged_warnings:
                                        warning = warnings_map.get(code)
                                        if not warning:
                                            continue
                                        MediaQCLog.objects.create(
                                            media=media,
                                            change_type=MediaQCLog.ChangeType.OCR_DATA,
                                            field_name="warning_acknowledged",
                                            old_value={"code": code},
                                            new_value={
                                                "acknowledged": True,
                                                "count": warning.get("count"),
                                            },
                                            description=(
                                                f"QC warning acknowledged: {warning.get('label')}"
                                            ),
                                            changed_by=user,
                                        )
                                    _create_qc_comment(media, qc_comment, user)
                                    messages.success(
                                        request,
                                        "Media approved and accessions created.",
                                    )
                                    return redirect("dashboard")
                    elif action == "return_intern":
                        try:
                            media.transition_qc(
                                Media.QCStatus.PENDING_INTERN,
                                user=user,
                                note=qc_comment or None,
                            )
                        except ValidationError as exc:
                            for message in _collect_validation_messages(exc):
                                manager.accession_form.add_error(None, message)
                                messages.error(request, message)
                        else:
                            media.refresh_from_db()
                            _create_qc_comment(media, qc_comment, user)
                            messages.success(request, "Media returned to interns.")
                            return redirect("dashboard")
                    elif action == "request_rescan":
                        try:
                            media.transition_qc(
                                Media.QCStatus.RESCAN,
                                user=user,
                                note=qc_comment or None,
                            )
                        except ValidationError as exc:
                            for message in _collect_validation_messages(exc):
                                manager.accession_form.add_error(None, message)
                                messages.error(request, message)
                        else:
                            media.refresh_from_db()
                            _create_qc_comment(media, qc_comment, user)
                            messages.success(request, "Media flagged for rescan.")
                            return redirect("dashboard")
                    elif action == "forward_expert":
                        try:
                            media.transition_qc(
                                Media.QCStatus.PENDING_EXPERT,
                                user=user,
                                note=qc_comment or None,
                            )
                        except ValidationError as exc:
                            for message in _collect_validation_messages(exc):
                                manager.accession_form.add_error(None, message)
                                messages.error(request, message)
                        else:
                            messages.success(
                                request, "Media forwarded for expert review."
                            )
                            return redirect("dashboard")
                    else:
                        if qc_comment:
                            try:
                                media.transition_qc(
                                    media.qc_status,
                                    user=user,
                                    note=qc_comment,
                                )
                            except ValidationError as exc:
                                for message in _collect_validation_messages(exc):
                                    manager.accession_form.add_error(None, message)
                                    messages.error(request, message)
                            else:
                                media.refresh_from_db()
                                _create_qc_comment(media, qc_comment, user)
                                messages.success(request, "Changes saved.")
                                return redirect("media_intern_qc", pk=media.uuid)
                        else:
                            messages.success(request, "Changes saved.")
                            return redirect("media_intern_qc", pk=media.uuid)
                else:
                    try:
                        media.transition_qc(
                            Media.QCStatus.PENDING_EXPERT,
                            user=user,
                        )
                    except ValidationError as exc:
                        for message in _collect_validation_messages(exc):
                            manager.accession_form.add_error(None, message)
                            messages.error(request, message)
                    else:
                        messages.success(
                            request, "Media forwarded for expert review."
                        )
                        return redirect("dashboard")

    if is_expert_user:
        _annotate_conflict_selections(conflict_details, selected_resolution)

    qc_diff = diff_result or manager.last_diff_result or diff_media_payload(
        manager.original_data,
        manager.data,
        rows_reordered=media.rows_rearranged,
    )
    qc_preview = build_preview_accession(
        manager.data,
        manager.accession_form,
        request_user=request.user,
    )

    form_media = _build_qc_form_media(manager)

    context = {
        "media": media,
        "accession_form": manager.accession_form,
        "row_formset": manager.row_formset,
        "ident_formset": manager.ident_formset,
        "specimen_formset": manager.specimen_formset,
        "reference_formset": manager.reference_formset,
        "fieldslip_formset": manager.fieldslip_formset,
        "row_contexts": manager.row_contexts,
        "storage_suggestions": manager.storage_suggestions,
        "storage_datalist_id": AccessionRowQCForm.storage_datalist_id,
        "qc_comment": qc_comment,
        "qc_comments": qc_comments,
        "latest_qc_comment": latest_qc_comment,
        "qc_history_logs": _get_qc_history(media, limit=10),
        "qc_conflicts": conflict_details if is_expert_user else [],
        "qc_diff": qc_diff,
        "qc_preview": qc_preview,
        "qc_acknowledged_warnings": acknowledged_warnings,
        "form_media": form_media,
        "is_expert": is_expert_user,
    }

    return render(request, "cms/qc/intern_wizard.html", context)


def _parse_conflict_resolution(post_data, conflicts):
    resolution_map: dict[str, dict[str, object]] = {}
    missing: list[str] = []

    conflicts_by_html = {
        conflict.get("html_key"): conflict
        for conflict in conflicts
        if conflict.get("html_key") and conflict.get("key")
    }

    for html_key, conflict in conflicts_by_html.items():
        key = conflict["key"]
        action = post_data.get(f"resolution_action__{html_key}")
        if not action:
            missing.append(key)
            continue

        if action == "new_instance":
            resolution_map[key] = {"action": "new_instance"}
            continue

        if action != "update_existing":
            missing.append(key)
            continue

        entry: dict[str, object] = {"action": "update_existing"}

        target_value = post_data.get(f"target_accession__{html_key}")
        if target_value and str(target_value).isdigit():
            entry["accession_id"] = int(target_value)

        fields: dict[str, object] = {}
        proposed = conflict.get("proposed", {})
        for field_name in ("type_status", "comment"):
            if post_data.get(f"apply_field__{html_key}__{field_name}"):
                fields[field_name] = proposed.get(field_name)
        entry["fields"] = fields

        references: list[int] = []
        for ref in proposed.get("references", []):
            index = ref.get("index")
            if index is None:
                continue
            field_name = f"add_reference__{html_key}__{index}"
            if post_data.get(field_name):
                try:
                    references.append(int(index))
                except (TypeError, ValueError):
                    continue
        entry["references"] = references

        field_slips: list[int] = []
        for slip in proposed.get("field_slips", []):
            index = slip.get("index")
            if index is None:
                continue
            field_name = f"add_field_slip__{html_key}__{index}"
            if post_data.get(field_name):
                try:
                    field_slips.append(int(index))
                except (TypeError, ValueError):
                    continue
        entry["field_slips"] = field_slips

        rows: list[str] = []
        for row in proposed.get("rows", []):
            html_suffix = row.get("html_suffix")
            specimen_suffix = row.get("specimen_suffix")
            if not html_suffix or specimen_suffix in (None, ""):
                continue
            if post_data.get(f"replace_row__{html_key}__{html_suffix}"):
                rows.append(str(specimen_suffix))
        entry["rows"] = rows

        resolution_map[key] = entry

    return resolution_map, missing


def _annotate_conflict_selections(conflicts, resolution_map):
    for conflict in conflicts:
        key = conflict.get("key")
        selection = resolution_map.get(key, {})
        conflict["selected_action"] = selection.get("action")
        conflict["selected_accession_id"] = selection.get("accession_id")
        fields = selection.get("fields") or {}
        conflict["selected_fields"] = set(fields.keys())
        rows = selection.get("rows") or []
        conflict["selected_rows"] = {str(value) for value in rows}
        references = selection.get("references") or []
        conflict["selected_references"] = {
            int(value) for value in references if str(value).isdigit()
        }
        field_slips = selection.get("field_slips") or []
        conflict["selected_field_slips"] = {
            int(value) for value in field_slips if str(value).isdigit()
        }


def _build_qc_form_media(manager: "MediaQCFormManager") -> FormsMedia:
    combined = FormsMedia()
    for formish in (
        getattr(manager, "accession_form", None),
        getattr(manager, "row_formset", None),
        getattr(manager, "ident_formset", None),
        getattr(manager, "specimen_formset", None),
        getattr(manager, "reference_formset", None),
        getattr(manager, "fieldslip_formset", None),
    ):
        if not formish:
            continue
        media = getattr(formish, "media", None)
        if media:
            combined += media
    return combined


@login_required
def MediaExpertQCWizard(request, pk):
    media = get_object_or_404(Media, uuid=pk)

    user = request.user
    if not (
        user.is_superuser
        or user.groups.filter(name__in=["Curators", "Collection Managers"]).exists()
    ):
        return HttpResponseForbidden("Expert access required.")

    manager = MediaQCFormManager(request, media)
    manager.build_forms()

    qc_comment = ""
    action = "save"
    selected_resolution: dict[str, dict[str, object]] = {}
    conflict_details = describe_accession_conflicts(media)
    acknowledged_warnings: set[str] = set()
    diff_result: dict[str, object] | None = None
    warnings_map: dict[str, dict[str, object]] = {}

    if request.method == "POST":
        qc_comment = (request.POST.get("qc_comment") or "").strip()
        action = request.POST.get("action") or "save"
        acknowledged_warnings = {
            value for value in request.POST.getlist("acknowledge_warnings") if value
        }

        if manager.forms_valid():
            try:
                diff_result = manager.save()
            except ValidationError as exc:
                for message in _collect_validation_messages(exc):
                    manager.accession_form.add_error(None, message)
                    messages.error(request, message)
            else:
                conflict_details = describe_accession_conflicts(media)
                resolution_map: dict[str, dict[str, object]] = {}
                missing_resolutions: list[str] = []

                if action == "approve" and conflict_details:
                    resolution_map, missing_resolutions = _parse_conflict_resolution(
                        request.POST, conflict_details
                    )
                    selected_resolution = resolution_map

                if diff_result:
                    warnings_map = {
                        warning.get("code"): warning
                        for warning in diff_result.get("warnings", [])
                        if warning.get("code")
                    }
                else:
                    warnings_map = {}

                if action == "approve":
                    processed = (media.ocr_data or {}).get("_processed_accessions") or []
                    if media.accession_id or processed:
                        message = (
                            "This media already has linked accessions and cannot be "
                            "approved again."
                        )
                        manager.accession_form.add_error(None, message)
                        messages.error(request, message)
                    elif missing_resolutions:
                        for key in missing_resolutions:
                            message = (
                                f"Select how to handle the existing accession {key} before approving."
                            )
                            manager.accession_form.add_error(None, message)
                            messages.error(request, message)
                    else:
                        unresolved_warnings = [
                            warning
                            for code, warning in warnings_map.items()
                            if code not in acknowledged_warnings
                        ]
                        if unresolved_warnings:
                            for warning in unresolved_warnings:
                                message = warning.get("message") or (
                                    "Review and acknowledge outstanding QC warnings before approving."
                                )
                                manager.accession_form.add_error(None, message)
                                messages.error(request, message)
                        else:
                            try:
                                with transaction.atomic():
                                    media.transition_qc(
                                        Media.QCStatus.APPROVED,
                                        user=user,
                                        note=qc_comment or None,
                                        resolution=resolution_map or None,
                                    )
                            except ValidationError as exc:
                                for message in _collect_validation_messages(exc):
                                    manager.accession_form.add_error(None, message)
                                    messages.error(request, message)
                                conflict_details = describe_accession_conflicts(media)
                                selected_resolution = resolution_map
                            except Exception as exc:
                                message = f"Importer error: {exc}"
                                manager.accession_form.add_error(None, message)
                                messages.error(request, message)
                                conflict_details = describe_accession_conflicts(media)
                                selected_resolution = resolution_map
                            else:
                                media.refresh_from_db()
                                for code in acknowledged_warnings:
                                    warning = warnings_map.get(code)
                                    if not warning:
                                        continue
                                    MediaQCLog.objects.create(
                                        media=media,
                                        change_type=MediaQCLog.ChangeType.OCR_DATA,
                                        field_name="warning_acknowledged",
                                        old_value={"code": code},
                                        new_value={
                                            "acknowledged": True,
                                            "count": warning.get("count"),
                                        },
                                        description=(
                                            f"QC warning acknowledged: {warning.get('label')}"
                                        ),
                                        changed_by=user,
                                    )
                                _create_qc_comment(media, qc_comment, user)
                                messages.success(
                                    request,
                                    "Media approved and accessions created.",
                                )
                                return redirect("dashboard")
                elif action == "return_intern":
                    try:
                        media.transition_qc(
                            Media.QCStatus.PENDING_INTERN,
                            user=user,
                            note=qc_comment or None,
                        )
                    except ValidationError as exc:
                        for message in _collect_validation_messages(exc):
                            manager.accession_form.add_error(None, message)
                            messages.error(request, message)
                    else:
                        media.refresh_from_db()
                        _create_qc_comment(media, qc_comment, user)
                        messages.success(
                            request,
                            "Media returned to interns for additional edits.",
                        )
                        return redirect("dashboard")
                elif action == "request_rescan":
                    try:
                        media.transition_qc(
                            Media.QCStatus.REJECTED,
                            user=user,
                            note=qc_comment or None,
                        )
                    except ValidationError as exc:
                        for message in _collect_validation_messages(exc):
                            manager.accession_form.add_error(None, message)
                            messages.error(request, message)
                    else:
                        media.refresh_from_db()
                        _create_qc_comment(media, qc_comment, user)
                        messages.success(request, "Media flagged for rescan.")
                        return redirect("dashboard")
                else:
                    if qc_comment:
                        try:
                            media.transition_qc(
                                media.qc_status,
                                user=user,
                                note=qc_comment,
                            )
                        except ValidationError as exc:
                            for message in _collect_validation_messages(exc):
                                manager.accession_form.add_error(None, message)
                                messages.error(request, message)
                        else:
                            media.refresh_from_db()
                            _create_qc_comment(media, qc_comment, user)
                            messages.success(request, "Changes saved.")
                            return redirect("media_expert_qc", pk=media.uuid)
                    else:
                        messages.success(request, "Changes saved.")
                        return redirect("media_expert_qc", pk=media.uuid)

    _annotate_conflict_selections(conflict_details, selected_resolution)
    qc_comments = _get_qc_comments(media)

    qc_diff = diff_result or manager.last_diff_result or diff_media_payload(
        manager.original_data,
        manager.data,
        rows_reordered=media.rows_rearranged,
    )
    qc_preview = build_preview_accession(
        manager.data,
        manager.accession_form,
        request_user=request.user,
    )

    form_media = _build_qc_form_media(manager)

    context = {
        "media": media,
        "accession_form": manager.accession_form,
        "row_formset": manager.row_formset,
        "ident_formset": manager.ident_formset,
        "specimen_formset": manager.specimen_formset,
        "reference_formset": manager.reference_formset,
        "fieldslip_formset": manager.fieldslip_formset,
        "row_contexts": manager.row_contexts,
        "storage_suggestions": manager.storage_suggestions,
        "storage_datalist_id": AccessionRowQCForm.storage_datalist_id,
        "qc_comment": qc_comment,
        "qc_comments": qc_comments,
        "qc_history_logs": _get_qc_history(media, limit=10),
        "qc_conflicts": conflict_details,
        "qc_diff": qc_diff,
        "qc_preview": qc_preview,
        "qc_acknowledged_warnings": acknowledged_warnings,
        "form_media": form_media,
    }

    return render(request, "cms/qc/expert_wizard.html", context)


@method_decorator(login_required, name="dispatch")
class LocalityListView(FilterView):
    model = Locality
    template_name = 'cms/locality_list.html'
    context_object_name = 'localities'
    paginate_by = 10
    filterset_class = LocalityFilter
    ordering = ("name",)

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.annotate(
            accession_count=Count("accession", distinct=True)
        ).order_by("name")


class LocalityPrintView(TemplateView):
    template_name = "cms/locality_print.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        localities = (
            Locality.objects.all()
            .order_by("name")
            .annotate(accession_count=Count("accession", distinct=True))
        )

        locality_entries = [
            {
                "name": locality.name,
                "abbreviation": locality.abbreviation,
                "ages": "/".join(
                    str(label) for label in locality.get_geological_times_display()
                ),
            }
            for locality in localities
        ]

        rows = []
        for index in range(0, len(locality_entries), 2):
            left_entry = locality_entries[index]
            right_entry = (
                locality_entries[index + 1]
                if index + 1 < len(locality_entries)
                else None
            )
            rows.append((left_entry, right_entry))

        context["locality_rows"] = rows
        context["geological_time_legend"] = [
            {"code": code, "label": str(label)}
            for code, label in Locality.GeologicalTime.choices
        ]
        return context


@method_decorator(login_required, name="dispatch")
class GeometryMapView(TemplateView):
    """Large map of Localities, Places, Accessions and Field Slips."""
    template_name = "cms/geometry_map.html"

    def render_to_response(self, context, **response_kwargs):
        response = super().render_to_response(context, **response_kwargs)
        response["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        failures = context["map_projection_errors"] = []
        entries = _related_geometry_map_entries(Locality.objects.all(), "locality", failures, main_only=True)
        entries += _related_geometry_map_entries(Place.objects.all(), "place", failures, main_only=True)
        accessions = Accession.objects.filter(merged_into__isnull=True)
        if not (
            user.is_superuser
            or user.groups.filter(name__in=["Collection Managers", "Curators"]).exists()
        ):
            accessions = accessions.filter(is_published=True)
        entries += _accession_map_entries(accessions, failures)
        if is_collection_manager(user):
            entries += _related_fieldslip_map_entries(FieldSlip.objects.all(), failures, main_only=True)
        context["map_geometries"] = entries
        layer_labels = [
            ("locality", _("Localities")), ("place", _("Places")), ("accession", _("Accessions")),
        ]
        if is_collection_manager(user):
            layer_labels.append(("fieldslip", _("Field Slips")))
        context["map_layers"] = [
            {"id": layer, "label": label, "visible": True} for layer, label in layer_labels
        ]
        return context


@method_decorator(login_required, name="dispatch")
class LocalityDetailView(DetailView):
    object: Locality
    model = Locality
    template_name = 'cms/locality_detail.html'
    context_object_name = 'locality'

    def render_to_response(self, context, **response_kwargs):
        response = super().render_to_response(context, **response_kwargs)
        if context.get("map_geometries"):
            response["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        context["geometries"] = list(self.object.geometries.order_by("-is_main", "pk"))
        failures = context["map_projection_errors"] = []
        context["map_geometries"] = [
            entry for geometry in context["geometries"] if geometry.srs_epsg in MAP_EPSGS
            if (entry := _geographic_geometry_map_entry(
                self.object, geometry, "locality", failures, own=True,
            )) is not None
        ]
        context["can_edit_geometry"] = is_collection_manager(user)
        context["map_geometries"].extend(_related_geometry_map_entries(
            Place.objects.filter(locality=self.object), "place", failures,
        ))
        if context["can_edit_geometry"]:
            context["map_geometries"].extend(_related_fieldslip_map_entries(
                FieldSlip.objects.filter(
                    accession_links__accession__specimen_prefix=self.object,
                ), failures
            ))
        context["map_layers"] = _geometry_map_layers(
            context["map_geometries"], _("This Locality"),
        )
        accessions = self.object.accession_set.all()
        can_view_restricted = user.is_authenticated and (
            user.is_superuser
            or user.groups.filter(name__in=["Collection Managers", "Curators"]).exists()
        )

        if not can_view_restricted:
            accessions = accessions.filter(is_published=True)

        accessions = prefetch_accession_related(accessions)

        paginator = Paginator(accessions, 10)
        page_number = self.request.GET.get('page')
        accessions = paginator.get_page(page_number)

        attach_accession_summaries(accessions)

        context['accessions'] = accessions
        context['page_obj'] = accessions
        context['is_paginated'] = accessions.paginator.num_pages > 1
        context['show_accession_staff_columns'] = can_view_restricted

        return context

    
    



@method_decorator(login_required, name="dispatch")
class PlaceListView(FilterView):
    model = Place
    template_name = 'cms/place_list.html'
    context_object_name = 'places'
    paginate_by = 10
    filterset_class = PlaceFilter


@method_decorator(login_required, name="dispatch")
class PlaceDetailView(DetailView):
    model = Place
    template_name = 'cms/place_detail.html'
    context_object_name = 'place'

    def render_to_response(self, context, **response_kwargs):
        response = super().render_to_response(context, **response_kwargs)
        if context.get("map_geometries"):
            response["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        children = Place.objects.filter(
            related_place=self.object, relation_type=PlaceRelation.PART_OF
        )
        context['children'] = children

        include_lower = self.request.GET.get("lower_geography") in {"1", "true", "on"}
        place_ids = {self.object.pk}
        frontier = {self.object.pk}
        while include_lower and frontier:
            child_ids = set(
                Place.objects.filter(
                    related_place_id__in=frontier,
                    relation_type=PlaceRelation.PART_OF,
                ).values_list("pk", flat=True)
            ) - place_ids
            place_ids.update(child_ids)
            frontier = child_ids

        accessions = Accession.objects.filter(site_id__in=place_ids)
        can_view_restricted = self.request.user.is_authenticated and (
            self.request.user.is_superuser
            or self.request.user.groups.filter(name__in=["Collection Managers", "Curators"]).exists()
        )
        if not can_view_restricted:
            accessions = accessions.filter(is_published=True)
        accessions = prefetch_accession_related(accessions).order_by(
            "collection__abbreviation", "specimen_prefix__abbreviation", "specimen_no"
        )
        paginator = Paginator(accessions, 10)
        accession_page = paginator.get_page(self.request.GET.get("page"))
        attach_accession_summaries(accession_page)
        context["accessions"] = accession_page
        context["include_lower_geography"] = include_lower
        context["accession_place_count"] = len(place_ids)
        geometries = list(self.object.geometries.order_by("-is_main", "pk"))
        context["geometries"] = geometries
        context["can_edit_geometry"] = can_manage_places(self.request.user)
        failures = context["map_projection_errors"] = []
        context["map_geometries"] = [
            entry for geometry in geometries if geometry.srs_epsg in MAP_EPSGS
            if (entry := _geographic_geometry_map_entry(
                self.object, geometry, "place", failures, own=True,
            )) is not None
        ]
        context["map_geometries"].extend(_related_geometry_map_entries(
            Locality.objects.filter(pk=self.object.locality_id), "locality", failures,
        ))
        context["map_geometries"].extend(_related_geometry_map_entries(
            Place.objects.filter(pk__in=place_ids - {self.object.pk}), "place", failures,
        ))
        if context["can_edit_geometry"]:
            context["map_geometries"].extend(_related_fieldslip_map_entries(
                FieldSlip.objects.filter(accession_links__accession__site_id__in=place_ids), failures
            ))
        context["map_layers"] = _geometry_map_layers(
            context["map_geometries"], _("This Place"),
        )
        return context


@login_required
@user_passes_test(is_collection_manager)
def upload_media(request, accession_id):
    accession = get_object_or_404(Accession, id=accession_id)

    if request.method == 'POST':
        form = MediaUploadForm(request.POST, request.FILES) # Important: request.FILES for file handling
        if form.is_valid():
            media = form.save(commit=False)
            media.accession = accession  # Link media to the correct accession
            media.save()
            return redirect('accession_detail', pk=accession_id)  # Redirect to accession detail page

    else:
        form = MediaUploadForm()

    return render(request, 'cms/upload_media.html', {'form': form, 'accession': accession})


@login_required
@user_passes_test(is_collection_manager)
def upload_reference_document(request: HttpRequest, reference_id: int) -> HttpResponse:
    reference = get_object_or_404(Reference, pk=reference_id)

    if request.method == "POST":
        form = ReferenceDocumentUploadForm(request.POST, request.FILES)
        if form.is_valid():
            document = form.save(commit=False)
            document.reference = reference
            document.save()
            return redirect("reference_detail", pk=reference.pk)
    else:
        form = ReferenceDocumentUploadForm()

    return render(
        request,
        "cms/reference_document_upload.html",
        {"form": form, "reference": reference},
    )


class LLMUsageReportFilterForm(forms.Form):
    start_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        label="Start date",
    )
    end_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        label="End date",
    )
    model_name = forms.ChoiceField(required=False, label="Model")

    def __init__(self, *args, **kwargs):
        model_choices = kwargs.pop("model_choices", [])
        super().__init__(*args, **kwargs)
        choices = [("", "All models")] + [(value, value) for value in model_choices]
        self.fields["model_name"].choices = choices

    def clean(self):
        cleaned_data = super().clean()
        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")
        if start_date and end_date and end_date < start_date:
            raise forms.ValidationError("End date cannot be before the start date.")
        return cleaned_data


def _coerce_decimal(value: object) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    try:
        return Decimal(str(value))
    except (ValueError, ArithmeticError):
        return Decimal("0")


@staff_member_required
@require_POST
def chatgpt_usage_sync(request):
    if not request.user.has_perm("cms.change_openaibillingsync"):
        raise PermissionDenied

    from .openai_billing import BillingSyncError, sync_costs

    try:
        sync_costs(timeout_seconds=45)
    except BillingSyncError as exc:
        messages.error(request, str(exc))
    except Exception as exc:
        # Do not expose provider credentials or raw exceptions in the response/log.
        logging.getLogger(__name__).error("OpenAI UI cost sync failed (%s).", type(exc).__name__)
        messages.error(request, "OpenAI costs could not be synchronized. Please retry or contact an administrator.")
    else:
        messages.success(request, "OpenAI costs synchronized. The usage report has been updated.")

    # Preserve report filters, but never redirect to a user-supplied URL.
    filters = {key: request.GET[key] for key in ("start_date", "end_date", "model_name") if key in request.GET}
    url = reverse("admin-chatgpt-usage")
    if filters:
        url += "?" + urlencode(filters)
    return redirect(url)


@staff_member_required
def chatgpt_usage_report(request):
    today = timezone.localdate()
    billing_today = timezone.now().astimezone(dt_timezone.utc).date()
    default_start = today - timedelta(days=30)

    base_qs = LLMUsageRecord.objects.all()
    model_values = list(
        base_qs.order_by("model_name").values_list("model_name", flat=True).distinct()
    )

    if request.GET:
        form = LLMUsageReportFilterForm(request.GET, model_choices=model_values)
        form_is_valid = form.is_valid()
    else:
        form = LLMUsageReportFilterForm(
            data={"start_date": default_start, "end_date": today},
            model_choices=model_values,
        )
        form_is_valid = form.is_valid()

    if form_is_valid:
        start_date = form.cleaned_data.get("start_date") or default_start
        end_date = form.cleaned_data.get("end_date") or today
        model_name = form.cleaned_data.get("model_name") or None
    else:
        start_date = default_start
        end_date = today
        model_name = None

    filtered_qs = base_qs
    if start_date:
        filtered_qs = filtered_qs.filter(created_at__date__gte=start_date)
    if end_date:
        filtered_qs = filtered_qs.filter(created_at__date__lte=end_date)
    if model_name:
        filtered_qs = filtered_qs.filter(model_name=model_name)

    daily_totals_qs = (
        filtered_qs
        .annotate(day=TruncDate("created_at"))
        .values("day")
        .order_by("day")
        .annotate(
            prompt_tokens=Sum("prompt_tokens"),
            completion_tokens=Sum("completion_tokens"),
            total_tokens=Sum("total_tokens"),
            cost_usd=Sum("cost_usd"),
            processing_seconds=Sum("processing_seconds"),
            record_count=Count("id"),
        )
    )

    weekly_totals_qs = (
        filtered_qs
        .annotate(week=TruncWeek("created_at"))
        .values("week")
        .order_by("week")
        .annotate(
            prompt_tokens=Sum("prompt_tokens"),
            completion_tokens=Sum("completion_tokens"),
            total_tokens=Sum("total_tokens"),
            cost_usd=Sum("cost_usd"),
            processing_seconds=Sum("processing_seconds"),
            record_count=Count("id"),
        )
    )

    totals = filtered_qs.aggregate(
        prompt_tokens=Sum("prompt_tokens"),
        completion_tokens=Sum("completion_tokens"),
        total_tokens=Sum("total_tokens"),
        cost_usd=Sum("cost_usd"),
        processing_seconds=Sum("processing_seconds"),
        record_count=Count("id"),
    )

    cumulative_cost = totals.get("cost_usd") or Decimal("0")
    total_processing_seconds = totals.get("processing_seconds") or Decimal("0")
    scans_processed = totals.get("record_count") or 0
    avg_processing_seconds = None
    if scans_processed:
        avg_processing_seconds = total_processing_seconds / Decimal(scans_processed)

    from .openai_billing import billing_summary

    billing_end_date = min(end_date, billing_today)
    billing = billing_summary(start_date, billing_end_date, model_name=model_name)
    budget_total = _coerce_decimal(getattr(settings, "LLM_USAGE_MONTHLY_BUDGET_USD", None))

    def _prepare_time_series(items, label_key):
        return {
            "labels": [entry[label_key].isoformat() if entry[label_key] else None for entry in items],
            "costs": [float(entry["cost_usd"] or 0) for entry in items],
            "total_tokens": [int(entry["total_tokens"] or 0) for entry in items],
            "processing_seconds": [float(entry.get("processing_seconds") or 0) for entry in items],
        }

    daily_totals = list(daily_totals_qs)
    weekly_totals = list(weekly_totals_qs)

    def _attach_average(entries: list[dict[str, Any]]) -> None:
        for entry in entries:
            total_seconds = _coerce_decimal(entry.get("processing_seconds"))
            entry["processing_seconds"] = total_seconds
            count = entry.get("record_count") or 0
            if count:
                entry["avg_processing_seconds"] = total_seconds / Decimal(count)
            else:
                entry["avg_processing_seconds"] = None

    _attach_average(daily_totals)
    _attach_average(weekly_totals)

    chart_data = {
        "daily": _prepare_time_series(daily_totals, "day"),
        "weekly": _prepare_time_series(weekly_totals, "week"),
    }

    context = {
        "filter_form": form,
        "daily_totals": daily_totals,
        "weekly_totals": weekly_totals,
        "totals": totals,
        "cumulative_cost": cumulative_cost,
        "total_processing_seconds": total_processing_seconds,
        "avg_processing_seconds": avg_processing_seconds,
        "scans_processed": scans_processed,
        "budget_total": budget_total,
        "billing": billing,
        "chart_data_json": json.dumps(chart_data, cls=DjangoJSONEncoder),
        "start_date": start_date,
        "end_date": end_date,
        "model_name": model_name,
    }

    return render(request, "admin/chatgpt_usage_report.html", context)


@staff_member_required
def upload_scan(request):
    """Stage and process a batch of scan images outside the watcher directory.

    Skip previously uploaded filenames; validate and route new scans immediately.
    """
    form_kwargs = {"max_upload_bytes": settings.SCAN_UPLOAD_MAX_BYTES}

    if request.method == 'POST':
        form = ScanUploadForm(request.POST, request.FILES, **form_kwargs)
        if form.is_valid():
            files = form.cleaned_data['files']
            total_files = len(files)
            with scan_upload_lock():
                existing = find_uploaded_scans(file.name for file in files)
                # The incoming watcher must never see partially saved web uploads.
                with TemporaryDirectory(prefix=".scan-upload-", dir=settings.MEDIA_ROOT) as staging:
                    fs = FileSystemStorage(location=staging)
                    for index, file in enumerate(files, start=1):
                        existing_folder = existing.get(file.name)
                        if existing_folder is not None:
                            location = (
                                f'into {existing_folder} folder'
                                if existing_folder else '(folder not recorded)'
                            )
                            messages.warning(
                                request,
                                f'Already uploaded {file.name} {location} '
                                f'({index} of {total_files})',
                            )
                            continue
                        saved_name = fs.save(file.name, file)
                        destination = process_file(Path(staging) / saved_name)
                        existing[file.name] = str(
                            destination.parent.relative_to(settings.MEDIA_ROOT)
                        ).replace("\\", "/")
                        messages.success(
                            request,
                            f'Uploaded {file.name} ({index} of {total_files})',
                        )
            return redirect('admin-upload-scan')
    else:
        form = ScanUploadForm(**form_kwargs)

    context = {
        'form': form,
        'scan_upload_max_bytes': settings.SCAN_UPLOAD_MAX_BYTES,
        'scan_upload_batch_max_bytes': settings.SCAN_UPLOAD_BATCH_MAX_BYTES,
        'scan_upload_timeout_seconds': settings.SCAN_UPLOAD_TIMEOUT_SECONDS,
    }

    return render(request, 'admin/upload_scan.html', context)


class SpecimenListUploadView(LoginRequiredMixin, PermissionRequiredMixin, FormView):
    template_name = "cms/specimen_list_upload.html"
    form_class = SpecimenListUploadForm
    permission_required = "cms.add_specimenlistpdf"
    success_url = reverse_lazy("specimen_list_upload")

    def form_valid(self, form):
        source_label = form.cleaned_data["source_label"]
        files = form.cleaned_data["files"]
        created: list[SpecimenListPDF] = []

        with transaction.atomic():
            for uploaded in files:
                pdf = SpecimenListPDF.objects.create(
                    source_label=source_label,
                    original_filename=uploaded.name,
                    stored_file=uploaded,
                    uploaded_by=self.request.user,
                )
                created.append(pdf)
                transaction.on_commit(
                    lambda pdf_id=pdf.id: queue_specimen_list_processing(pdf_id)
                )

        count = len(created)
        if count:
            messages.success(
                self.request,
                ngettext(
                    "Queued %(count)d specimen list PDF for processing.",
                    "Queued %(count)d specimen list PDFs for processing.",
                    count,
                )
                % {"count": count},
            )
        return redirect(self.get_success_url())


class SpecimenListQueueView(LoginRequiredMixin, PermissionRequiredMixin, FilterView):
    template_name = "cms/specimen_list_queue.html"
    filterset_class = SpecimenListPageFilter
    paginate_by = 25
    permission_required = "cms.review_specimenlistpage"

    def dispatch(self, request, *args, **kwargs):
        if not getattr(settings, "FEATURE_REVIEW_UI_ENABLED", True):
            raise Http404("Specimen list review UI is disabled.")
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return (
            SpecimenListPage.objects.select_related("pdf", "assigned_reviewer")
            .filter(page_type=SpecimenListPage.PageType.SPECIMEN_LIST_DETAILS)
            .order_by("pipeline_status", "pdf_id", "page_number")
        )


class SpecimenListOCRQueueView(LoginRequiredMixin, PermissionRequiredMixin, FilterView):
    template_name = "cms/specimen_list_ocr_queue.html"
    filterset_class = SpecimenListPageFilter
    paginate_by = 25
    permission_required = "cms.review_specimenlistpage"

    def dispatch(self, request, *args, **kwargs):
        if not getattr(settings, "FEATURE_REVIEW_UI_ENABLED", True):
            raise Http404("Specimen list review UI is disabled.")
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return (
            SpecimenListPage.objects.select_related("pdf", "assigned_reviewer")
            .exclude(review_status=SpecimenListPage.ReviewStatus.APPROVED)
            .order_by("pipeline_status", "pdf_id", "page_number")
        )


class SpecimenListRowCandidateForm(forms.Form):
    row_id = forms.IntegerField(widget=forms.HiddenInput)
    status = forms.ChoiceField(
        choices=SpecimenListRowCandidate.ReviewStatus.choices,
        label=_("Row status"),
        widget=forms.Select(attrs={"class": "w3-select"}),
    )
    data = forms.JSONField(
        required=False,
        label=_("Row data JSON"),
        widget=forms.Textarea(attrs={"class": "w3-input", "rows": 4}),
    )


class SpecimenListRowReviewView(LoginRequiredMixin, PermissionRequiredMixin, FilterView):
    template_name = "cms/specimen_list_row_review.html"
    filterset_class = SpecimenListRowCandidateFilter
    paginate_by = 25
    permission_required = "cms.review_specimenlistrowcandidate"

    def get_queryset(self):
        return (
            SpecimenListRowCandidate.objects.select_related("page", "page__pdf", "page__assigned_reviewer")
            .order_by("page_id", "row_index")
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["row_status_choices"] = SpecimenListRowCandidate.ReviewStatus.choices
        return context

    def post(self, request, *args, **kwargs):
        form = SpecimenListRowCandidateForm(request.POST)
        if not form.is_valid():
            messages.error(request, _("Please correct the row review form errors."))
            return redirect(".")

        row_id = form.cleaned_data["row_id"]
        action = request.POST.get("action", "")
        with transaction.atomic():
            row = (
                SpecimenListRowCandidate.objects.select_for_update()
                .select_related("page", "page__pdf")
                .get(pk=row_id)
            )
            update_fields: list[str] = []

            if action == "approve":
                if not can_approve_specimen_list_page(request.user):
                    raise PermissionDenied
            elif action == "reject":
                row.status = SpecimenListRowCandidate.ReviewStatus.REJECTED
                update_fields.append("status")
            else:
                row.status = form.cleaned_data["status"]
                update_fields.append("status")

            data = form.cleaned_data.get("data")
            if data is not None:
                row.data = data
                update_fields.append("data")

            if update_fields:
                row.save(update_fields=update_fields + ["updated_at"])

            if action == "approve":
                approve_row(row=row, reviewer=request.user)

        messages.success(request, _("Row candidate updated."))
        return redirect(".")


class SpecimenListPageReviewView(LoginRequiredMixin, PermissionRequiredMixin, View):
    permission_required = "cms.change_specimenlistpage"

    def dispatch(self, request, *args, **kwargs):
        if not getattr(settings, "FEATURE_REVIEW_UI_ENABLED", True):
            raise Http404("Specimen list review UI is disabled.")
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, pk):
        page = self._get_page(request, pk)
        read_only = request.GET.get("mode") == "view" or page.pipeline_status == SpecimenListPage.PipelineStatus.APPROVED
        if page.review_status == SpecimenListPage.ReviewStatus.APPROVED and not read_only:
            messages.info(request, _("This page has already been approved."))
            return redirect("specimen_list_queue")
        if page.page_type in {
            SpecimenListPage.PageType.SPECIMEN_LIST_DETAILS,
            SpecimenListPage.PageType.SPECIMEN_LIST_RELATIONS,
        }:
            if not read_only:
                page = self._claim_page(request, pk)
        context = self._build_context(request, page, read_only=read_only)
        return render(request, self._get_template_name(page), context)

    def post(self, request, pk):
        page = self._get_page(request, pk)
        read_only = request.GET.get("mode") == "view" or page.pipeline_status == SpecimenListPage.PipelineStatus.APPROVED
        if read_only:
            messages.info(request, _("Viewing mode: edits are disabled."))
            target_url = page.get_absolute_url()
            return redirect(f"{target_url}?mode=view")
        if page.review_status == SpecimenListPage.ReviewStatus.APPROVED:
            messages.info(request, _("This page has already been approved."))
            return redirect("specimen_list_queue")
        if page.page_type not in {
            SpecimenListPage.PageType.SPECIMEN_LIST_DETAILS,
            SpecimenListPage.PageType.SPECIMEN_LIST_RELATIONS,
        }:
            context = self._build_context(request, page)
            return render(request, self._get_template_name(page), context)
        action = request.POST.get("action")
        if action in {"approve", "reject", "release", "not_specimen_list"}:
            if action == "approve":
                low_confidence_only = request.GET.get("low_confidence") in {"1", "true", "yes", "on"}
                confidence_threshold = Decimal(
                    str(getattr(settings, "SPECIMEN_LIST_LOW_CONFIDENCE_THRESHOLD", "0.7"))
                )
                column_order = self._build_column_order(page, low_confidence_only, confidence_threshold)
                formset = self._build_row_formset(
                    request,
                    page,
                    column_order,
                    low_confidence_only,
                    confidence_threshold,
                )
                if formset.is_valid():
                    self._save_row_formset(page, formset, column_order)
                else:
                    messages.error(request, _("Please correct the row review form errors."))
                    context = self._build_context(request, page, formset=formset)
                    return render(request, self._get_template_name(page), context)
            try:
                page = self._update_review_status(request, pk, action)
            except ValidationError as exc:
                messages.error(request, " ".join(str(message) for message in exc.messages))
                context = self._build_context(request, page)
                return render(request, self._get_template_name(page), context)
            except PermissionDenied:
                raise
            except Exception:
                if action != "approve":
                    raise
                messages.error(
                    request,
                    _("Page approval could not be completed because of a system error. Please try again."),
                )
                return redirect("specimen_list_queue")

            if action == "approve":
                page.refresh_from_db()
                if page.review_status != SpecimenListPage.ReviewStatus.APPROVED:
                    row_errors: list[str] = []
                    for row in page.row_candidates.all().order_by("row_index"):
                        import_result = (row.data or {}).get("_import_result")
                        if not isinstance(import_result, dict):
                            continue
                        errors = import_result.get("errors")
                        if not isinstance(errors, list) or not errors:
                            continue
                        error_text = ", ".join(str(err) for err in errors)
                        row_errors.append(
                            _("Row %(index)s: %(errors)s")
                            % {"index": row.row_index + 1, "errors": error_text}
                        )

                    if row_errors:
                        messages.error(request, " ".join(row_errors))
                    else:
                        messages.error(
                            request,
                            _("Page approval did not complete. Please review row data and try again."),
                        )
                    context = self._build_context(request, page)
                    return render(request, self._get_template_name(page), context)
            return redirect("specimen_list_queue")
        else:
            low_confidence_only = request.GET.get("low_confidence") in {"1", "true", "yes", "on"}
            confidence_threshold = Decimal(
                str(getattr(settings, "SPECIMEN_LIST_LOW_CONFIDENCE_THRESHOLD", "0.7"))
            )
            column_order = self._build_column_order(page, low_confidence_only, confidence_threshold)
            formset = self._build_row_formset(
                request,
                page,
                column_order,
                low_confidence_only,
                confidence_threshold,
            )
            if formset.is_valid():
                self._save_row_formset(page, formset, column_order)
                messages.success(request, _("Row updates saved."))
            else:
                messages.error(request, _("Please correct the row review form errors."))
                context = self._build_context(request, page, formset=formset)
                return render(request, self._get_template_name(page), context)
        context = self._build_context(request, page)
        return render(request, self._get_template_name(page), context)

    def _get_template_name(self, page: SpecimenListPage) -> str:
        if page.page_type in {
            SpecimenListPage.PageType.SPECIMEN_LIST_DETAILS,
            SpecimenListPage.PageType.SPECIMEN_LIST_RELATIONS,
        }:
            return "cms/page_review.html"
        return "cms/specimen_list_page_detail.html"

    def _get_page(self, request, pk: int) -> SpecimenListPage:
        return SpecimenListPage.objects.select_related("pdf", "assigned_reviewer").get(pk=pk)

    def _claim_page(self, request, pk: int) -> SpecimenListPage:
        return acquire_review_lock(
            page_id=pk,
            reviewer=request.user,
            allow_override=can_override_review_lock(request.user),
        )

    def _update_review_status(
        self, request, pk: int, action: str | None
    ) -> SpecimenListPage:
        with transaction.atomic():
            page = (
                SpecimenListPage.objects.select_for_update()
                .select_related("pdf", "assigned_reviewer")
                .get(pk=pk)
            )
            if page.assigned_reviewer and page.assigned_reviewer != request.user:
                if not lock_is_expired(page.locked_at):
                    return page

            now_time = timezone.now()
            if action == "release":
                return release_review_lock(
                    page_id=pk,
                    reviewer=request.user,
                    allow_override=can_override_review_lock(request.user),
                )
            elif action == "approve":
                if not can_approve_specimen_list_page(request.user):
                    raise PermissionDenied
                approve_page(page=page, reviewer=request.user)
                page.refresh_from_db()
            elif action == "reject":
                page.pipeline_status = SpecimenListPage.PipelineStatus.REJECTED
                page.review_status = SpecimenListPage.ReviewStatus.REJECTED
                page.reviewed_at = now_time
                page.locked_at = None
                page.save(
                    update_fields=[
                        "pipeline_status",
                        "review_status",
                        "reviewed_at",
                        "locked_at",
                    ]
                )
            elif action == "not_specimen_list":
                page.page_type = SpecimenListPage.PageType.OTHER
                page.pipeline_status = SpecimenListPage.PipelineStatus.REJECTED
                page.review_status = SpecimenListPage.ReviewStatus.REJECTED
                page.reviewed_at = now_time
                page.locked_at = None
                page.save(
                    update_fields=[
                        "page_type",
                        "pipeline_status",
                        "review_status",
                        "reviewed_at",
                        "locked_at",
                    ]
                )
            return page

    def _build_context(
        self,
        request,
        page: SpecimenListPage,
        *,
        formset: forms.BaseFormSet | None = None,
        read_only: bool = False,
    ) -> dict[str, Any]:
        lock_expired = lock_is_expired(page.locked_at)
        low_confidence_only = request.GET.get("low_confidence") in {"1", "true", "yes", "on"}
        confidence_threshold = Decimal(
            str(getattr(settings, "SPECIMEN_LIST_LOW_CONFIDENCE_THRESHOLD", "0.7"))
        )
        is_specimen_list = page.page_type in {
            SpecimenListPage.PageType.SPECIMEN_LIST_DETAILS,
            SpecimenListPage.PageType.SPECIMEN_LIST_RELATIONS,
        }
        column_order = self._build_column_order(page, low_confidence_only, confidence_threshold)
        if formset is None:
            formset = self._build_row_formset(request, page, column_order, low_confidence_only, confidence_threshold)
        low_confidence_ids = set(
            str(row.id)
            for row in SpecimenListRowCandidate.objects.filter(page=page)
            .exclude(confidence__isnull=True)
            .filter(confidence__lt=confidence_threshold)
        )
        column_label_pairs = [
            ("red_dot", _("Red Dot")),
            ("green_dot", _("Green Dot")),
            ("accession_number", _("Accession Number")),
            ("field_number", _("Field Number")),
            ("taxon", _("Taxon")),
            ("element", _("Element")),
            ("element_raw", _("Element (raw OCR)")),
            ("element_corrected", _("Element (corrected)")),
            ("tooth_marking_detections", _("Tooth-marking detections")),
            ("locality", _("Locality")),
            ("review_comment", _("Review comment")),
            ("row_index", _("Row")),
        ]
        return {
            "page": page,
            "formset": formset,
            "lock_expired": lock_expired,
            "lock_ttl_seconds": SPECIMEN_LIST_LOCK_TTL_SECONDS,
            "can_take_over": lock_expired,
            "is_specimen_list": is_specimen_list,
            "low_confidence_only": low_confidence_only,
            "confidence_threshold": confidence_threshold,
            "column_order": column_order,
            "column_label_pairs": column_label_pairs,
            "column_table_colspan": len(column_label_pairs) + 1,
            "low_confidence_ids": low_confidence_ids,
            "read_only": read_only,
        }

    def _build_row_formset(
        self,
        request,
        page: SpecimenListPage,
        column_order: list[str],
        low_confidence_only: bool,
        confidence_threshold: Decimal,
    ) -> forms.BaseFormSet:
        queryset = SpecimenListRowCandidate.objects.filter(page=page).order_by("row_index")
        if low_confidence_only:
            queryset = queryset.filter(confidence__lt=confidence_threshold)

        form_class = self._build_row_form_class(column_order)
        RowFormSet = forms.formset_factory(form_class, extra=1, can_delete=True)

        if request.method == "POST":
            return RowFormSet(request.POST, prefix="rows")

        initial = []
        for row in queryset:
            row_data = row.data or {}
            row_initial = {
                "row_id": row.id,
                "status": row.status,
                "row_index": row.row_index + 1,
                "red_dot": self._coerce_boolean(row_data.get("red_dot")),
                "green_dot": self._coerce_boolean(row_data.get("green_dot")),
            }
            for column in column_order:
                value = row_data.get(column, "")
                if column == "tooth_marking_detections" and value not in (None, ""):
                    value = json.dumps(value, ensure_ascii=False)
                row_initial[column] = value
            extra_data = {
                key: value
                for key, value in row_data.items()
                if key not in column_order and not str(key).startswith("_")
                and key not in {"red_dot", "green_dot", "review_comment"}
            }
            if extra_data:
                row_initial["data_json"] = json.dumps(extra_data, ensure_ascii=False)
            row_initial["review_comment"] = row_data.get("review_comment", "")
            initial.append(row_initial)
        return RowFormSet(initial=initial, prefix="rows")

    def _build_row_form_class(self, column_order: list[str]) -> type[forms.Form]:
        status_choices = SpecimenListRowCandidate.ReviewStatus.choices
        fields: dict[str, forms.Field] = {
            "row_id": forms.IntegerField(required=False, widget=forms.HiddenInput),
            "red_dot": forms.BooleanField(
                required=False,
                label=_("Red Dot"),
                widget=forms.CheckboxInput(attrs={"class": "w3-check"}),
            ),
            "green_dot": forms.BooleanField(
                required=False,
                label=_("Green Dot"),
                widget=forms.CheckboxInput(attrs={"class": "w3-check"}),
            ),
            "accession_number": forms.CharField(
                required=False,
                label=_("Accession Number"),
                widget=forms.TextInput(attrs={"class": "w3-input"}),
            ),
            "field_number": forms.CharField(
                required=False,
                label=_("Field Number"),
                widget=forms.TextInput(attrs={"class": "w3-input"}),
            ),
            "taxon": forms.CharField(
                required=False,
                label=_("Taxon"),
                widget=forms.TextInput(attrs={"class": "w3-input"}),
            ),
            "element": forms.CharField(
                required=False,
                label=_("Element"),
                widget=forms.TextInput(attrs={"class": "w3-input"}),
            ),
            "element_raw": forms.CharField(
                required=False,
                label=_("Element (raw OCR)"),
                widget=forms.TextInput(
                    attrs={
                        "class": "w3-input review-narrow",
                        "readonly": "readonly",
                        "aria-readonly": "true",
                    }
                ),
            ),
            "element_corrected": forms.CharField(
                required=False,
                label=_("Element (corrected)"),
                widget=forms.TextInput(
                    attrs={
                        "class": "w3-input review-narrow",
                        "readonly": "readonly",
                        "aria-readonly": "true",
                    }
                ),
            ),
            "tooth_marking_detections": forms.CharField(
                required=False,
                label=_("Tooth-marking detections"),
                widget=forms.Textarea(
                    attrs={
                        "class": "w3-input review-narrow",
                        "rows": 2,
                        "readonly": "readonly",
                        "aria-readonly": "true",
                    }
                ),
            ),
            "locality": forms.CharField(
                required=False,
                label=_("Locality"),
                widget=forms.TextInput(attrs={"class": "w3-input"}),
            ),
            "data_json": forms.JSONField(
                required=False,
                label=_("Data Json"),
                widget=forms.Textarea(
                    attrs={
                        "class": "w3-input review-narrow",
                        "rows": 3,
                        "readonly": "readonly",
                        "aria-readonly": "true",
                    }
                ),
            ),
            "review_comment": forms.CharField(
                required=False,
                label=_("Review comment"),
                widget=forms.Textarea(attrs={"class": "w3-input", "rows": 2}),
            ),
            "row_index": forms.CharField(
                required=False,
                label=_("Row"),
                widget=forms.TextInput(
                    attrs={
                        "class": "w3-input review-narrow",
                        "readonly": "readonly",
                        "aria-readonly": "true",
                    }
                ),
            ),
            "status": forms.ChoiceField(
                choices=status_choices,
                required=False,
                label=_("Row status"),
                widget=forms.HiddenInput(),
            ),
        }
        ordered_names = [
            "red_dot",
            "green_dot",
            "accession_number",
            "field_number",
            "taxon",
            "element",
            "element_raw",
            "element_corrected",
            "tooth_marking_detections",
            "locality",
            "review_comment",
            "row_index",
        ]
        class SpecimenListRowForm(forms.Form):
            pass

        SpecimenListRowForm.base_fields = fields

        def _init(self, *args, **kwargs):
            super(SpecimenListRowForm, self).__init__(*args, **kwargs)
            self.ordered_fields = [(name, self[name]) for name in ordered_names]

        SpecimenListRowForm.__init__ = _init
        return SpecimenListRowForm

    def _save_row_formset(
        self,
        page: SpecimenListPage,
        formset: forms.BaseFormSet,
        column_order: list[str],
    ) -> None:
        with transaction.atomic():
            row_map = {
                row.id: row
                for row in SpecimenListRowCandidate.objects.filter(page=page)
            }

            next_index = (
                SpecimenListRowCandidate.objects.filter(page=page)
                .order_by("-row_index")
                .values_list("row_index", flat=True)
                .first()
            )
            next_index = (next_index + 1) if next_index is not None else 0

            for form in formset:
                if not form.cleaned_data:
                    continue
                row_id = form.cleaned_data.get("row_id")
                row = row_map.get(row_id) if row_id else None
                if form.cleaned_data.get("DELETE"):
                    if row:
                        row.delete()
                    continue

                data = {}
                has_content = False
                for column in column_order:
                    value = form.cleaned_data.get(column)
                    if column == "tooth_marking_detections":
                        value = row.data.get("tooth_marking_detections") if row else None
                    if column in {"element_raw", "element_corrected"}:
                        value = row.data.get(column) if row else None
                    if value not in (None, ""):
                        has_content = True
                        data[column] = value
                    else:
                        data[column] = None

                data["red_dot"] = bool(form.cleaned_data.get("red_dot"))
                data["green_dot"] = bool(form.cleaned_data.get("green_dot"))
                data["review_comment"] = form.cleaned_data.get("review_comment") or ""

                data_json_payload = form.cleaned_data.get("data_json")
                if isinstance(data_json_payload, dict):
                    data.update(data_json_payload)

                if row_id:
                    if not row:
                        continue
                    existing_data = dict(row.data or {})
                    if "_original_data" not in existing_data:
                        existing_data["_original_data"] = {
                            key: value
                            for key, value in existing_data.items()
                            if not str(key).startswith("_")
                        }
                    existing_data.update(data)
                    row.data = existing_data
                    row.status = form.cleaned_data.get("status") or row.status
                    row.save(update_fields=["data", "status", "updated_at"])
                    continue

                if not has_content:
                    continue
                status = (
                    form.cleaned_data.get("status")
                    or SpecimenListRowCandidate.ReviewStatus.EDITED
                )
                SpecimenListRowCandidate.objects.create(
                    page=page,
                    row_index=next_index,
                    data=data,
                    status=status,
                )
                next_index += 1

    def _build_column_order(
        self,
        page: SpecimenListPage,
        low_confidence_only: bool,
        confidence_threshold: Decimal,
    ) -> list[str]:
        return [
            "accession_number",
            "field_number",
            "taxon",
            "element",
            "element_raw",
            "element_corrected",
            "tooth_marking_detections",
            "locality",
            "review_comment",
        ]

    @staticmethod
    def _coerce_boolean(value: object) -> bool:
        if value in (True, False):
            return bool(value)
        if value is None:
            return False
        return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _count_pending_scans() -> int:
    pending_dir = Path(settings.MEDIA_ROOT) / "uploads" / "pending"
    if not pending_dir.exists():
        return 0
    return sum(1 for _ in pending_dir.glob("*"))


def _should_loop(request) -> bool:
    flag = request.GET.get("loop", "").lower()
    return flag in {"1", "true", "yes", "on"}


def _parse_ocr_limit(request) -> int | None:
    raw = request.GET.get("limit")
    if not raw:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _compute_expected_total(attempted: int, remaining: int, limit: int | None) -> int:
    if limit is None:
        return attempted + remaining
    return max(attempted, min(limit, attempted + remaining))


@staff_member_required
def do_ocr(request):
    """Process pending scans sequentially, looping if requested."""

    loop = _should_loop(request)
    limit_hint = _parse_ocr_limit(request)
    if not loop:
        pending_total = _count_pending_scans()
        limit_options = [100 * i for i in range(1, 11)]
        selection_error = None
        choice_value: str | None = None

        if request.method == "POST":
            choice = request.POST.get("scan_limit") or ""
            choice_value = choice
            valid_values = {str(option) for option in limit_options}
            if choice == "all":
                selected_limit = None
            elif choice in valid_values:
                selected_limit = int(choice)
            else:
                selected_limit = None
                selection_error = "Please choose one of the available options."

            if selection_error is None and pending_total == 0:
                messages.info(request, "No pending scans to process.")
                return redirect("admin-do-ocr")

            if selection_error is None:
                query_params: dict[str, str] = {"loop": "1"}
                if selected_limit:
                    query_params["limit"] = str(selected_limit)
                url = reverse("admin-do-ocr")
                if query_params:
                    url = f"{url}?{urlencode(query_params)}"
                return redirect(url)

        context = {
            "pending_total": pending_total,
            "limit_options": limit_options,
            "selection_error": selection_error,
            "selected_choice": choice_value,
        }
        return render(request, "admin/do_ocr_prompt.html", context)

    (
        successes,
        failures,
        total,
        errors,
        jammed,
        processed_filenames,
        insufficient_quota,
    ) = process_pending_scans(limit=1)
    latest_filename = processed_filenames[-1] if processed_filenames else None

    aggregated: dict[str, Any] | None = None
    if loop:
        stats = request.session.get("ocr_loop_stats", {
            "successes": 0,
            "failures": 0,
            "attempted": 0,
            "errors": [],
        })
        stats["successes"] += successes
        stats["failures"] += failures
        stats["attempted"] += total
        stats.setdefault("errors", [])
        stats["errors"].extend(errors)
        stats.setdefault("latest_filename", None)
        stats.setdefault("expected_total", None)
        stats.setdefault("insufficient_quota", False)
        stats["insufficient_quota"] = stats["insufficient_quota"] or insufficient_quota
        stats.setdefault("limit", limit_hint)
        if limit_hint is not None:
            stats["limit"] = limit_hint
        if latest_filename:
            stats["latest_filename"] = latest_filename
        if jammed:
            stats["jammed"] = jammed
        aggregated = stats
        request.session["ocr_loop_stats"] = stats
        request.session.modified = True

    remaining = _count_pending_scans()
    errors_list = list(aggregated["errors"]) if aggregated else list(errors)
    attempted_total = aggregated["attempted"] if aggregated else total
    insufficient_quota_flag = (
        aggregated.get("insufficient_quota") if aggregated else insufficient_quota
    )
    selected_limit = aggregated.get("limit") if aggregated else limit_hint
    expected_total = _compute_expected_total(attempted_total, remaining, selected_limit)
    if aggregated is not None:
        aggregated["expected_total"] = expected_total
        if aggregated.get("latest_filename") is None and latest_filename:
            aggregated["latest_filename"] = latest_filename

    # Sanitize error messages for external exposure: extract only the scan filename portion.
    def _sanitize_ocr_errors(error_list):
        sanitized = []
        for msg in error_list:
            if msg == "insufficient_quota":
                continue
            # Expected format: "{filename}: {exception}"
            parts = msg.split(':', 1)
            filename = parts[0].strip() if parts else "Unknown"
            sanitized.append(filename)
        return sanitized

    sanitized_errors = _sanitize_ocr_errors(errors_list)
    detail = {
        "successes": aggregated["successes"] if aggregated else successes,
        "failures": aggregated["failures"] if aggregated else failures,
        "attempted": attempted_total,
        "errors": sanitized_errors,
        "jammed": aggregated.get("jammed") if aggregated else jammed,
        "remaining": remaining,
        "loop": loop,
        "expected_total": aggregated.get("expected_total") if aggregated else expected_total,
        "latest_filename": aggregated.get("latest_filename") if aggregated else latest_filename,
        "current_index": attempted_total,
        "insufficient_quota": insufficient_quota_flag,
        "limit": selected_limit,
    }

    if request.headers.get("HX-Request") or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse(detail)

    limit_reached = (
        detail["limit"] is not None and detail["current_index"] >= detail["limit"]
    )

    if (
        loop
        and remaining > 0
        and not detail["jammed"]
        and not detail["insufficient_quota"]
        and not limit_reached
    ):
        query_params = {"loop": "1"}
        if detail["limit"] is not None:
            query_params["limit"] = str(detail["limit"])
        next_url = f"{reverse('admin-do-ocr')}?{urlencode(query_params)}"
        expected_display = detail["expected_total"] or detail["attempted"]
        latest_segment = (
            f" (Latest: {detail['latest_filename']})"
            if detail["latest_filename"]
            else ""
        )
        body = (
            "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>Continuing OCR…</title><meta http-equiv=\"refresh\" content=\"0; url={next_url}\"></head>"
            "<body><p>Continuing OCR… scan "
            f"{detail['current_index']} of {expected_display}{latest_segment}.</p></body></html>"
        )
        response = HttpResponse(body)
        response["Refresh"] = f"0;url={next_url}"
        return response

    if loop and "ocr_loop_stats" in request.session:
        del request.session["ocr_loop_stats"]
        request.session.modified = True

    if detail["attempted"] == 0:
        messages.info(request, "No pending scans to process.")
        # Show only affected scan file names, not raw error messages
    else:
        expected_display = detail["expected_total"] or detail["attempted"]
        latest_segment = (
            f" Latest scan: {detail['latest_filename']}."
            if detail["latest_filename"]
            else ""
        )
        messages.info(
            request,
            f"Processed {detail['successes']} of {expected_display} scans this run.{latest_segment}",
        )

    if detail["failures"]:
        error_text = "; ".join(detail["errors"])
        messages.error(request, f"OCR failed for {detail['failures']} scans: {error_text}")
    if detail["jammed"]:
        messages.error(
            request,
            (
                "OCR halted because scan "
                f"{detail['jammed']} timed out after three attempts. Please investigate before retrying."
            ),
        )
    if detail["insufficient_quota"]:
        messages.error(
            request,
            (
                "OCR aborted because the OpenAI quota has been exhausted. "
                "The current scan remains in the pending folder. Please review your plan and retry later."
            ),
        )
    return redirect('admin:index')

@login_required
@user_passes_test(is_collection_manager)
def accession_create(request):
    if request.method == 'POST':
        form = AccessionForm(request.POST, request.FILES)
        if form.is_valid():
            accession = form.save(commit=False)
            accession.accessioned_by = request.user

            accession.save()  # Now the PK is assigned
            form.save_m2m()   # In case future fields need this

            return redirect('accession_list')
    else:
        form = AccessionForm()

    return render(request, 'cms/accession_form.html', {'form': form})

@login_required
@user_passes_test(is_collection_manager)
def accession_edit(request, pk):
    accession = get_object_or_404(Accession, pk=pk)

    if request.method == 'POST':
        form = AccessionForm(request.POST, request.FILES, instance=accession)
        if form.is_valid():
            form.save()
            return redirect('accession_detail', pk=accession.pk)
    else:
        form = AccessionForm(instance=accession)

    return render(request, 'cms/accession_form.html', {'form': form})

@login_required
@user_passes_test(is_collection_manager)
def add_accession_row(request, accession_id):
    accession = get_object_or_404(Accession, id=accession_id)
    
    if request.method == 'POST':
        form = AddAccessionRowForm(request.POST, request.FILES, accession=accession)
        if form.is_valid():
            accession_row = form.save(commit=False)
            accession_row.accession = accession  # Link accession_row to the correct accession
            accession_row.save()
            return redirect('accession_detail', pk=accession_id)  # Redirect to accession detail page
    else:
        form = AddAccessionRowForm(accession=accession)
    return render(request, 'cms/add_accession_row.html', {'form': form, 'accession': accession})

@login_required
@user_passes_test(lambda user: is_collection_manager(user) or is_researcher(user))
def add_comment_to_accession(request, accession_id):
    accession = get_object_or_404(Accession, id=accession_id)

    if request.method == 'POST':
        form = AccessionCommentForm(request.POST)
        if form.is_valid():
            accession_comment = form.save(commit=False)
            accession_comment.specimen_no = accession  # Link comment to the correct accession (specimen no)
            accession_comment.status = 'N'
            accession_comment.save()
            return redirect('accession_detail', pk=accession_id)  # Redirect to accession detail page

    else:
        form = AccessionCommentForm()

    return render(request, 'cms/add_accession_comment.html', {'form': form, 'accession': accession})

@login_required
@user_passes_test(is_collection_manager)
def add_reference_to_accession(request, accession_id):
    accession = get_object_or_404(Accession, id=accession_id)

    if request.method == 'POST':
        form = AccessionReferenceForm(request.POST)
        if form.is_valid():
            accession_reference = form.save(commit=False)
            accession_reference.accession = accession  # Link reference to the correct accession
            accession_reference.save()
            return redirect('accession_detail', pk=accession_id)  # Redirect to accession detail page

    else:
        form = AccessionReferenceForm()
    
    return render(request, 'cms/add_accession_reference.html', {'form': form, 'accession': accession})


class AccessionReferenceUpdateView(LoginRequiredMixin, CollectionManagerAccessMixin, UpdateView):
    model = AccessionReference
    form_class = AccessionReferenceForm
    template_name = "cms/edit_accession_reference.html"
    raise_exception = True

    def get_success_url(self):
        return reverse("accession_detail", args=[self.object.accession_id])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("accession", self.object.accession)
        context.setdefault("page_title", _("Edit accession reference"))
        return context

@login_required
@user_passes_test(is_collection_manager)
def add_identification_to_accession_row(request, accession_row_id):
    accession_row = get_object_or_404(AccessionRow, id=accession_row_id)
    taxonomy = []

    if request.method == 'POST':
        form = AccessionRowIdentificationForm(request.POST)
        if form.is_valid():
            accession_row_identification = form.save(commit=False)
            accession_row_identification.accession_row = accession_row  # Link specimen to the correct accession_row
            accession_row_identification.save()
            return redirect('accessionrow_detail', pk=accession_row_id)  # Redirect to accession row detail page
        else:
            print("Form errors:", form.errors)  # Debugging output
    else:
        form = AccessionRowIdentificationForm()

    return render(
        request,
        'cms/add_accession_row_identification.html',
        {
            'form': form,
            'accession_row': accession_row,
        }
    )

@login_required
@user_passes_test(is_collection_manager)
def add_specimen_to_accession_row(request, accession_row_id):
    accession_row = get_object_or_404(AccessionRow, id=accession_row_id)

    if request.method == 'POST':
        form = AccessionRowSpecimenForm(request.POST)
        if form.is_valid():
            accession_row_specimen = form.save(commit=False)
            accession_row_specimen.accession_row = accession_row  # Link specimen to the correct accession_row
            accession_row_specimen.save()
            return redirect('accessionrow_detail', pk=accession_row_id)  # Redirect to accession row detail page
        else:
            print("Form errors:", form.errors)  # Debugging output
    else:
        form = AccessionRowSpecimenForm()

    return render(request, 'cms/add_accession_row_specimen.html', {'form': form, 'accession_row': accession_row})

@login_required
@user_passes_test(is_collection_manager)
def edit_specimen_element(request, element_id):
    """Edit an existing specimen element (NatureOfSpecimen)."""
    element = get_object_or_404(NatureOfSpecimen, id=element_id)
    accession_row = element.accession_row
    
    if request.method == 'POST':
        form = AccessionRowSpecimenForm(request.POST, instance=element)
        if form.is_valid():
            form.save()
            return redirect('accessionrow_detail', pk=accession_row.id)
    else:
        form = AccessionRowSpecimenForm(instance=element)
    
    return render(request, 'cms/edit_accession_row_specimen.html', {
        'form': form, 
        'accession_row': accession_row,
        'element': element
    })

@login_required
@user_passes_test(is_collection_manager)
def edit_identification(request, identification_id):
    """Edit an existing Identification record."""
    identification = get_object_or_404(Identification, id=identification_id)
    accession_row = identification.accession_row

    if request.method == 'POST':
        form = AccessionRowIdentificationForm(request.POST, instance=identification)
        if form.is_valid():
            form.save()
            return redirect('accessionrow_detail', pk=accession_row.id)
    else:
        form = AccessionRowIdentificationForm(instance=identification)
    
    return render(request, 'cms/edit_accession_row_identification.html', {
        'form': form, 
        'accession_row': accession_row,
        'identification': identification
    })

@login_required
@user_passes_test(is_collection_manager)
def add_geology_to_accession(request, accession_id):
    accession = get_object_or_404(Accession, id=accession_id)

    if request.method == 'POST':
        form = AccessionGeologyForm(request.POST)
        if form.is_valid():
            accession_geology = form.save(commit=False)
            accession_geology.accession = accession
            accession_geology.save()
            return redirect('accession_detail', pk=accession_id)
        else:
            print("Form errors:", form.errors)  # Debugging output
    else:
        form = AccessionGeologyForm()

    return render(request, 'cms/add_accession_geology.html', {'form': form, 'accession': accession})

class PreparationListView(LoginRequiredMixin, PreparationAccessMixin, FilterView):
    """ List all preparations. """
    model = Preparation
    template_name = "cms/preparation_list.html"
    context_object_name = "preparations"
    paginate_by = 10
    ordering = ["-created_on"]
    filterset_class = PreparationFilter

    def test_func(self):
        user = self.request.user
        return (
            user.is_superuser or 
            user.groups.filter(name__in=["Curators", "Collection Managers"]).exists()
        )
    
    def get_queryset(self):
        qs = super().get_queryset()
        return qs.annotate(
            accession_label=Concat(
                'accession_row__accession__specimen_prefix__abbreviation',
                Value(' '),
                'accession_row__accession__specimen_no',
                'accession_row__specimen_suffix',
                output_field=CharField()
            )
        )

class PreparationDetailView(LoginRequiredMixin, DetailView):
    """ Show details of a single preparation. """
    model = Preparation
    template_name = "cms/preparation_detail.html"
    context_object_name = "preparation"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        preparation = self.object
        context["can_edit"] = (
            user.is_superuser
            or (
                user.groups.filter(name="Curators").exists()
                and user == preparation.curator
            )
            or (
                user.groups.filter(name="Preparators").exists()
                and user == preparation.preparator
            )
        )
        context["history_entries"] = build_history_entries(preparation)
        return context

class PreparationCreateView(LoginRequiredMixin, CreateView):
    """ Create a new preparation record. """
    model = Preparation
    form_class = PreparationForm
    template_name = "cms/preparation_form.html"

    def form_valid(self, form):
        """ Auto-assign the current user as the preparator if not set. """
        if not form.instance.preparator:
            form.instance.preparator = self.request.user
        return super().form_valid(form)

    def test_func(self):
        user = self.request.user
        return (
            user.is_superuser or 
            user.groups.filter(name__in=["Curators", "Collection Managers"]).exists()
        )

class PreparationUpdateView(LoginRequiredMixin, UserPassesTestMixin, UpdateView):
    """ Update an existing preparation. """
    model = Preparation
    form_class = PreparationForm
    template_name = "cms/preparation_form.html"

    def test_func(self):
        preparation = self.get_object()
        user = self.request.user

        # Admins can always edit
        if user.is_superuser:
            return True

        # Curators can edit only if they are assigned as the curator
        if user.groups.filter(name="Curators").exists() and user == preparation.curator:
            return True

        # Preparators can edit their own preparations
        if user.groups.filter(name="Preparators").exists() and user == preparation.preparator:
            return True

        return False

    def get_form(self, *args, **kwargs):
        form = super().get_form(*args, **kwargs)
        user = self.request.user

        # Restrict status choices for preparators
        if user.groups.filter(name="Preparators").exists() and user == self.get_object().preparator:
            status_field = form.fields.get("status")
            if status_field:
                status_field.choices = [
                    choice for choice in status_field.choices
                    if choice[0] not in [PreparationStatus.APPROVED, PreparationStatus.DECLINED]
                ]
                status_field.error_messages[
                    "invalid_choice"
                ] = "You cannot set status to Approved or Declined."

        # Restrict status choices for curators
        if user.groups.filter(name="Curators").exists() and user == self.get_object().curator:
            status_field = form.fields.get("status")
            if status_field:
                status_field.choices = [
                    (PreparationStatus.APPROVED, PreparationStatus.APPROVED.label),
                    (PreparationStatus.DECLINED, PreparationStatus.DECLINED.label),
                ]
                status_field.error_messages[
                    "invalid_choice"
                ] = "You can only set status to Approved or Declined."
            curator_field = form.fields.get("curator")
            if curator_field:
                curator_field.initial = user
                curator_field.disabled = True

        return form

    def form_valid(self, form):
        user = self.request.user

        if user.groups.filter(name="Preparators").exists() and user == self.get_object().preparator:
            if form.cleaned_data.get("status") in [PreparationStatus.APPROVED, PreparationStatus.DECLINED]:
                form.add_error("status", "You cannot set status to Approved or Declined.")
                return self.form_invalid(form)

        if user.groups.filter(name="Curators").exists() and user == self.get_object().curator:
            status = form.cleaned_data.get("status")
            if status not in [PreparationStatus.APPROVED, PreparationStatus.DECLINED]:
                form.add_error("status", "You can only set status to Approved or Declined.")
                return self.form_invalid(form)
            form.instance.curator = user
            form.instance.approval_status = status.lower()

        return super().form_valid(form)

class PreparationDeleteView(LoginRequiredMixin, UserPassesTestMixin, DeleteView):
    """ Delete a preparation record. """
    model = Preparation
    success_url = reverse_lazy("preparation_list")
    template_name = "cms/preparation_confirm_delete.html"

    def test_func(self):
        preparation = self.get_object()
        user = self.request.user

        # Allow admins always
        if user.is_superuser:
            return True

        # Allow curators if they are not the preparator
        return user != preparation.preparator and user.groups.filter(name="Curators").exists()


class PreparationApproveView(LoginRequiredMixin, UserPassesTestMixin, UpdateView):
    """ Allows a curator to approve or decline a preparation. """
    model = Preparation
    form_class = PreparationApprovalForm
    template_name = "cms/preparation_approve.html"

    def test_func(self):
        preparation = self.get_object()
        user = self.request.user

        # Allow admins always
        if user.is_superuser:
            return True

        # Allow curators if they are not the preparator
        return user != preparation.preparator and user.groups.filter(name="Curators").exists()

    def form_valid(self, form):
        """ Auto-set approval date when curator approves or declines. """
        preparation = form.save(commit=False)
        preparation.curator = self.request.user
        preparation.approval_date = now()
        preparation.save()
        return redirect("preparation_detail", pk=preparation.pk)

class PreparationMediaUploadView(View):
    def get(self, request, pk):
        preparation = get_object_or_404(Preparation, pk=pk)

        # Permission check
        if not request.user.is_authenticated or (
            not request.user.is_superuser and
            not request.user.groups.filter(name__in=["Curators", "Collection Managers"]).exists()
        ):
            return redirect("preparation_detail", pk=pk)

        form = PreparationMediaUploadForm()
        return render(request, "cms/preparation_media_upload.html", {
            "form": form,
            "preparation": preparation,
        })

    def post(self, request, pk):
        preparation = get_object_or_404(Preparation, pk=pk)

        if not request.user.is_authenticated or (
            not request.user.is_superuser and
            not request.user.groups.filter(name__in=["Curators", "Collection Managers"]).exists()
        ):
            return redirect("preparation_detail", pk=pk)

        form = PreparationMediaUploadForm(request.POST, request.FILES)
        if form.is_valid():
            files = request.FILES.getlist("media_files")
            context = form.cleaned_data["context"]
            notes = form.cleaned_data["notes"]

            for file in files:
                media = Media.objects.create(
                    media_location=file,
#                    created_by=request.user
                )
                PreparationMedia.objects.create(
                    preparation=preparation,
                    media=media,
                    context=context,
                    notes=notes
                )
            return redirect("preparation_detail", pk=pk)

        return render(request, "cms/preparation_media_upload.html", {
            "form": form,
            "preparation": preparation,
        })


@login_required
def inventory_start(request):
    """Start an inventory session or display expected specimens."""
    if request.method == "POST":
        shelf_ids = request.POST.getlist("shelf_ids")
        if shelf_ids:
            request.session["inventory_shelf_ids"] = shelf_ids
            messages.success(request, "Inventory session started.")
            return redirect("inventory_start")

    shelf_ids = request.session.get("inventory_shelf_ids")
    if shelf_ids:
        selected_shelf_ids = [int(s) for s in shelf_ids]
        active_prep_qs = Preparation.objects.filter(
            status__in=[PreparationStatus.PENDING, PreparationStatus.IN_PROGRESS]
        ).select_related("original_storage", "temporary_storage")

        specimens = (
            AccessionRow.objects
            .filter(
                Q(storage_id__in=selected_shelf_ids) |
                Q(
                    preparations__original_storage_id__in=selected_shelf_ids,
                    preparations__status__in=[PreparationStatus.PENDING, PreparationStatus.IN_PROGRESS],
                )
            )
            .select_related("accession", "storage")
            .prefetch_related(Prefetch("preparations", queryset=active_prep_qs, to_attr="active_preparations"))
            .order_by(
                "storage__area",
                "accession__collection__abbreviation",
                "accession__specimen_prefix__abbreviation",
                "accession__specimen_no",
                "accession__instance_number",
                "specimen_suffix",
            )
            .distinct()
        )

        specimens = list(specimens)
        for spec in specimens:
            if getattr(spec, "active_preparations", []):
                prep = spec.active_preparations[0]
                spec.display_shelf = prep.original_storage or spec.storage
                spec.current_location = prep.temporary_storage or spec.storage
            else:
                spec.display_shelf = spec.storage
                spec.current_location = spec.storage

        shelves = Storage.objects.all()
        context = {
            "specimens": specimens,
            "status_choices": InventoryStatus.choices,
            "shelves": shelves,
            "selected_shelf_ids": selected_shelf_ids,
        }
        return render(request, "inventory/session.html", context)

    shelves = Storage.objects.all()
    return render(request, "inventory/start.html", {"shelves": shelves})


@require_POST
@login_required
def inventory_update(request):
    specimen_id = request.POST.get("specimen_id")
    status = request.POST.get("status")
    if not specimen_id:
        return JsonResponse({"success": False}, status=400)
    specimen = get_object_or_404(AccessionRow, id=specimen_id)
    if status in dict(InventoryStatus.choices):
        specimen.status = status
    else:
        specimen.status = None
    specimen.save(update_fields=["status"])
    return JsonResponse({"success": True})


@require_POST
@login_required
def inventory_reset(request):
    shelf_ids = request.POST.getlist("shelf_ids")
    if not shelf_ids:
        return JsonResponse({"success": False}, status=400)
    AccessionRow.objects.filter(
        Q(storage_id__in=shelf_ids) |
        Q(
            preparations__original_storage_id__in=shelf_ids,
            preparations__status__in=[PreparationStatus.PENDING, PreparationStatus.IN_PROGRESS],
        )
    ).update(status=None)
    return JsonResponse({"success": True})


@require_POST
@login_required
def inventory_clear(request):
    request.session.pop("inventory_shelf_ids", None)
    return JsonResponse({"success": True})


@require_POST
@login_required
def inventory_log_unexpected(request):
    identifier = request.POST.get("identifier")
    if not identifier:
        return JsonResponse({"success": False}, status=400)
    UnexpectedSpecimen.objects.create(identifier=identifier)
    return JsonResponse({"success": True})

class HistoryTabContextMixin:
    """Provide change history context and tab metadata when permitted."""

    detail_tab_template: str = ""
    history_tab_template: str = ""
    tabs_context_key: str = "tabs"
    detail_tab_id: str = "details"
    history_tab_id: str = "history"
    detail_tab_label: str = _("Details")
    history_tab_label: str = _("Change log")
    detail_tab_icon: str = "fa-circle-info"
    history_tab_icon: str = "fa-clock-rotate-left"

    def can_view_history(self) -> bool:
        return is_collection_manager(self.request.user) or self.request.user.is_superuser

    def get_history_entries(self):
        if not self.can_view_history():
            return []
        return build_history_entries(self.object)

    def get_detail_tab_definition(self):
        return {
            "id": self.detail_tab_id,
            "slug": getattr(self, "detail_tab_slug", None) or self.detail_tab_id,
            "label": self.detail_tab_label or _("Details"),
            "icon": self.detail_tab_icon,
            "template": self.detail_tab_template,
            "active": True,
        }

    def get_history_tab_definition(self):
        if not self.can_view_history():
            return None
        return {
            "id": self.history_tab_id,
            "slug": getattr(self, "history_tab_slug", None) or self.history_tab_id,
            "label": self.history_tab_label,
            "icon": self.history_tab_icon,
            "template": self.history_tab_template,
        }

    def get_tab_definitions(self):
        tabs = [self.get_detail_tab_definition()]
        history_tab = self.get_history_tab_definition()
        if history_tab:
            tabs.append(history_tab)
        return tabs

    def add_history_tab_context(self, context):
        context["history_entries"] = self.get_history_entries()
        context[self.tabs_context_key] = self.get_tab_definitions()
        return context


class GenerateAccessionBatchView(LoginRequiredMixin, CollectionManagerAccessMixin, FormView):
    template_name = "cms/accession_batch_form.html"
    form_class = AccessionNumberSeriesAdminForm
    success_url = reverse_lazy("accession-wizard")

    def dispatch(self, request, *args, **kwargs):
        has_active_series = AccessionNumberSeries.objects.active_for_user(
            request.user
        ).exists()

        if has_active_series and not request.user.is_superuser:
            messages.error(
                request,
                _("You already have an active accession number series."),
            )
            return redirect("dashboard")

        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.setdefault("initial", {})
        if not self.request.user.is_superuser:
            kwargs["initial"]["user"] = self.request.user
        kwargs["request_user"] = self.request.user
        return kwargs

    def get_form(self, form_class=None):
        form = super().get_form(form_class)

        user_field = form.fields.get("user")
        if user_field:
            if self.request.user.is_superuser:
                user_field.queryset = User.objects.order_by("username")
            else:
                user_field.queryset = User.objects.filter(pk=self.request.user.pk)
                user_field.initial = self.request.user
                if not user_field.widget.is_hidden:
                    user_field.widget = forms.HiddenInput(attrs=user_field.widget.attrs)

        count_field = form.fields.get("count")
        if count_field:
            count_field.max_value = 100

        return form

    def form_valid(self, form):
        count = form.cleaned_data.get("count")
        if count and count > 100:
            form.add_error(
                "count",
                _("You can generate up to 100 accession numbers at a time."),
            )
            return self.form_invalid(form)

        target_user = form.cleaned_data.get("user") or self.request.user
        form.instance.user = target_user
        form.instance.is_active = True

        self.object = form.save()
        messages.success(
            self.request,
            _("Accession number series created successfully."),
        )
        return super().form_valid(form)

    def get_success_url(self):
        if (
            self.request.user.is_superuser
            and getattr(self, "object", None)
            and self.object.user != self.request.user
        ):
            return reverse("dashboard")
        return super().get_success_url()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("series_remaining", None)
        context.setdefault("series_range", None)
        context.setdefault("title", _("Accession Numbers"))
        context.setdefault("method", "post")
        context.setdefault("action", self.request.path)
        return context


class DrawerRegisterAccessMixin(CollectionManagerAccessMixin):
    pass


class StorageListView(LoginRequiredMixin, CollectionManagerAccessMixin, FilterView):
    model = Storage
    template_name = "cms/storage_list.html"
    context_object_name = "storages"
    paginate_by = 10
    filterset_class = StorageFilter

    def get_queryset(self):
        return (
            Storage.objects.select_related("parent_area")
            .prefetch_related("storage_set")
            .annotate(specimen_count=Count("accessionrow", distinct=True))
            .order_by("area")
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_edit"] = (
            is_collection_manager(self.request.user) or self.request.user.is_superuser
        )
        return context


class StorageDetailView(
    LoginRequiredMixin, CollectionManagerAccessMixin, HistoryTabContextMixin, DetailView
):
    model = Storage
    template_name = "cms/storage_detail.html"
    context_object_name = "storage"
    tabs_context_key = "storage_tabs"
    detail_tab_template = "cms/tabs/storage_details.html"
    history_tab_template = "cms/tabs/storage_history.html"
    detail_tab_id = "storage-details"
    history_tab_id = "storage-history"
    detail_tab_label = _("Details")

    def get_queryset(self):
        accession_rows = AccessionRow.objects.select_related(
            "accession__collection",
            "accession__specimen_prefix",
        ).order_by(
            "accession__collection__abbreviation",
            "accession__specimen_no",
            "specimen_suffix",
        )
        child_storages = Storage.objects.select_related("parent_area").order_by("area")
        return (
            Storage.objects.select_related("parent_area")
            .prefetch_related(
                Prefetch("accessionrow_set", queryset=accession_rows, to_attr="prefetched_rows"),
                Prefetch("storage_set", queryset=child_storages, to_attr="child_storages"),
            )
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_edit"] = (
            is_collection_manager(self.request.user) or self.request.user.is_superuser
        )
        specimens = getattr(self.object, "prefetched_rows", [])
        paginator = Paginator(specimens, 10)
        page_number = self.request.GET.get("page")
        page_obj = paginator.get_page(page_number)
        context["specimen_page_obj"] = page_obj
        context["specimens"] = page_obj.object_list
        context["specimen_count"] = paginator.count
        context["children"] = getattr(self.object, "child_storages", [])
        context = self.add_history_tab_context(context)
        return context


class StorageCreateView(LoginRequiredMixin, CollectionManagerAccessMixin, CreateView):
    model = Storage
    form_class = StorageForm
    template_name = "cms/storage_form.html"
    success_url = reverse_lazy("storage_list")


class StorageUpdateView(LoginRequiredMixin, CollectionManagerAccessMixin, UpdateView):
    model = Storage
    form_class = StorageForm
    template_name = "cms/storage_form.html"
    success_url = reverse_lazy("storage_list")


class DrawerRegisterListView(LoginRequiredMixin, DrawerRegisterAccessMixin, FilterView):
    model = DrawerRegister
    template_name = "cms/drawerregister_list.html"
    context_object_name = "drawers"
    paginate_by = 10
    filterset_class = DrawerRegisterFilter

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_edit"] = (
            is_collection_manager(self.request.user) or self.request.user.is_superuser
        )
        return context


class DrawerRegisterReorderView(LoginRequiredMixin, DrawerRegisterAccessMixin, View):
    def post(self, request, *args, **kwargs):
        data = json.loads(request.body)
        order = data.get("order", [])
        # Assign larger priority values to items appearing earlier in the
        # provided order so they are shown first when ordered descending.
        for priority, pk in enumerate(reversed(order), start=1):
            DrawerRegister.objects.filter(pk=pk).update(priority=priority)
        return JsonResponse({"status": "ok"})


class DrawerRegisterDetailView(
    LoginRequiredMixin, DrawerRegisterAccessMixin, HistoryTabContextMixin, DetailView
):
    model = DrawerRegister
    template_name = "cms/drawerregister_detail.html"
    tabs_context_key = "drawer_tabs"
    detail_tab_template = "cms/tabs/drawerregister_details.html"
    history_tab_template = "cms/tabs/drawerregister_history.html"
    detail_tab_id = "drawer-details"
    history_tab_id = "drawer-history"
    detail_tab_label = _("Details")

    def get_queryset(self):
        user_model = get_user_model()
        return (
            super()
            .get_queryset()
            .prefetch_related(
                Prefetch(
                    "localities",
                    queryset=Locality.objects.order_by("name", "pk"),
                ),
                Prefetch(
                    "taxa",
                    queryset=Taxon.objects.order_by("taxon_name", "pk"),
                ),
                Prefetch(
                    "scanning_users",
                    queryset=user_model.objects.order_by(
                        "last_name", "first_name", "pk"
                    ),
                ),
                Prefetch(
                    "scans",
                    queryset=Scanning.objects.select_related("user").order_by(
                        "-start_time", "pk"
                    ),
                ),
            )
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_edit"] = (
            is_collection_manager(self.request.user) or self.request.user.is_superuser
        )
        context = self.add_history_tab_context(context)
        return context


class DrawerRegisterCreateView(LoginRequiredMixin, DrawerRegisterAccessMixin, CreateView):
    model = DrawerRegister
    form_class = DrawerRegisterForm
    template_name = "cms/drawerregister_form.html"
    success_url = reverse_lazy("drawerregister_list")


class DrawerRegisterUpdateView(LoginRequiredMixin, DrawerRegisterAccessMixin, UpdateView):
    model = DrawerRegister
    form_class = DrawerRegisterForm
    template_name = "cms/drawerregister_form.html"
    success_url = reverse_lazy("drawerregister_list")


class ManualQCImportView(LoginRequiredMixin, PermissionRequiredMixin, FormView):
    template_name = "cms/manual_import_form.html"
    form_class = ManualQCImportForm
    permission_required = "cms.can_import_manual_qc"
    raise_exception = True
    success_url = reverse_lazy("manual_qc_import")

    error_session_key = "cms_manual_qc_error_report"

    def dispatch(self, request, *args, **kwargs):
        ensure_manual_qc_permission()
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        if request.GET.get("download") == "errors":
            return self._download_error_report()
        return super().get(request, *args, **kwargs)

    def form_valid(self, form: ManualQCImportForm):  # type: ignore[override]
        result = form.execute_import(self.request.user)
        self._store_error_report(result)

        if result.success_count:
            messages.success(
                self.request,
                _("Imported %(success)d manual QC rows.")
                % {"success": result.success_count},
            )

        if result.error_count:
            messages.warning(
                self.request,
                _(
                    "%(error)d rows could not be imported. Download the error report for details."
                )
                % {"error": result.error_count},
            )

        context = self.get_context_data(
            form=self.get_form_class()(),
            result=result,
        )
        return self.render_to_response(context)

    def form_invalid(self, form):
        self._clear_error_report()
        return super().form_invalid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("result", None)
        return context

    def _store_error_report(self, result: ManualImportSummary) -> None:
        if result.error_count:
            self.request.session[self.error_session_key] = result.build_error_report()
            self.request.session.modified = True
        else:
            self._clear_error_report()

    def _clear_error_report(self) -> None:
        if self.error_session_key in self.request.session:
            del self.request.session[self.error_session_key]
            self.request.session.modified = True

    def _download_error_report(self) -> HttpResponse:
        report = self.request.session.get(self.error_session_key)
        if not report:
            raise Http404("No manual QC error report available.")

        response = HttpResponse(report, content_type="text/csv")
        response["Content-Disposition"] = (
            'attachment; filename="manual-qc-import-errors.csv"'
        )
        return response


@login_required
def start_scan(request, pk):
    drawer = get_object_or_404(DrawerRegister, pk=pk)
    scanning_utils.auto_complete_scans(
        Scanning.objects.filter(user=request.user, end_time__isnull=True)
    )
    Scanning.objects.create(
        drawer=drawer, user=request.user, start_time=scanning_utils.nairobi_now()
    )
    return redirect("dashboard")


@login_required
def stop_scan(request, pk):
    drawer = get_object_or_404(DrawerRegister, pk=pk)
    scan = (
        Scanning.objects.filter(drawer=drawer, user=request.user, end_time__isnull=True)
        .order_by("-start_time")
        .first()
    )
    if scan:
        auto_end = scanning_utils.calculate_scan_auto_end(scan.start_time)
        scan.end_time = min(scanning_utils.nairobi_now(), auto_end)
        scan.save()
    return redirect("dashboard")
    
