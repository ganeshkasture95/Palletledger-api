"""Thin HTTP layer: validate input, call a service or selector, shape the output."""

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdminOrAuditor, IsAdminOrTechnician
from config.exceptions import DomainError

from . import selectors, services
from .models import Location, Movement, Pallet, Shuttle
from .serializers import (
    LoadSerializer,
    MovementSerializer,
    PalletDetailSerializer,
    PalletSummarySerializer,
    ShuttleSerializer,
    UnloadSerializer,
)

DEFAULT_MOVEMENT_LIMIT = 20
MAX_MOVEMENT_LIMIT = 100


def serialize_cell(location: Location, pallet: Pallet | None) -> dict:
    return {
        "code": location.code,
        "row": location.row,
        "column": location.column,
        "kind": location.kind,
        "pallet": PalletSummarySerializer(pallet).data if pallet else None,
    }


class WarehouseView(APIView):
    """GET /api/warehouse/ - the map. All roles."""

    def get(self, request):
        cells, summary = selectors.warehouse_map()
        return Response(
            {
                "cells": [serialize_cell(loc, pallet) for loc, pallet in cells],
                "summary": summary,
                "server_time": timezone.localtime(),
            }
        )


class LocationDetailView(APIView):
    """GET /api/locations/{code}/ - one cell with full pallet details. All roles."""

    def get(self, request, code):
        location = get_object_or_404(Location, code=code.strip().upper())
        pallet = (
            selectors.in_stock_pallets()
            .filter(location=location)
            .select_related("location", "loaded_by", "unloaded_by")
            .first()
        )
        movements = selectors.recent_movements(limit=5, location=location)
        return Response(
            {
                "location": {"code": location.code, "row": location.row, "column": location.column, "kind": location.kind},
                "pallet": PalletDetailSerializer(pallet).data if pallet else None,
                "recent_movements": MovementSerializer(movements, many=True).data,
            }
        )


class LoadView(APIView):
    """POST /api/operations/load/ - admin, technician."""

    permission_classes = [IsAdminOrTechnician]

    def post(self, request):
        data = LoadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        fields = dict(data.validated_data)
        pallet = services.load_pallet(user=request.user, location_code=fields.pop("location"), **fields)
        return Response(
            {"pallet": PalletDetailSerializer(pallet).data, "location": pallet.location.code},
            status=status.HTTP_201_CREATED,
        )


class UnloadView(APIView):
    """POST /api/operations/unload/ - admin, technician."""

    permission_classes = [IsAdminOrTechnician]

    def post(self, request):
        data = UnloadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        pallet = services.unload_pallet(
            user=request.user,
            location_code=data.validated_data["location"],
            pallet_id=data.validated_data["pallet_id"],
        )
        return Response({"pallet": PalletDetailSerializer(pallet).data, "location": pallet.location.code})


class ShuttleView(APIView):
    """GET /api/shuttle/ - all roles."""

    def get(self, request):
        shuttle = Shuttle.objects.order_by("id").first()
        if shuttle is None:
            raise DomainError("SHUTTLE_NOT_CONFIGURED", "No shuttle is configured yet.", status_code=404)
        last = Movement.objects.order_by("-created_at").values_list("created_at", flat=True).first()
        return Response({**ShuttleSerializer(shuttle).data, "last_operation_at": last})


class DashboardView(APIView):
    """GET /api/dashboard/ - admin, auditor."""

    permission_classes = [IsAdminOrAuditor]

    def get(self, request):
        in_stock = selectors.in_stock_pallets().select_related("location", "loaded_by").order_by(
            "location__row", "location__column"
        )
        return Response(
            {
                "current": selectors.occupancy_summary(in_stock.count()),
                "history": selectors.occupancy_history(),
                "history_definition": selectors.HISTORY_DEFINITION,
                "in_stock": PalletDetailSerializer(in_stock, many=True).data,
                "recent_movements": MovementSerializer(selectors.recent_movements(limit=10), many=True).data,
            }
        )


class MovementListView(APIView):
    """GET /api/movements/?limit=20 - all roles, newest first, max 100."""

    def get(self, request):
        try:
            limit = int(request.query_params.get("limit", DEFAULT_MOVEMENT_LIMIT))
        except ValueError:
            limit = DEFAULT_MOVEMENT_LIMIT
        limit = max(1, min(limit, MAX_MOVEMENT_LIMIT))
        return Response(MovementSerializer(selectors.recent_movements(limit=limit), many=True).data)
