"""The 7 LangGraph nodes for Agent 2: Shipment Consolidation Agent."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.agent2.config import Agent2Settings, get_agent2_settings
from app.agent2.llm import evaluate_cluster_safety_llm, generate_proposals_llm
from app.agent2.models import ConsolidationGroup, ConsolidationGroupShipment
from app.agent2.optimizer import evaluate_costs_and_wait_times, pack_cluster_with_ortools
from app.agent2.schemas import (
    Agent6HandoffPayload,
    CandidateCluster,
    GeoPoint,
    IncompatiblePair,
    PackedGroupCandidate,
    PendingShipment,
    UngroupedShipment,
)
from app.agent2.spatial import cluster_shipments_spatial_time
from app.agent2.state import Agent2State
from app.models import EventOutbox, ShipmentRecord

logger = logging.getLogger("agent2.nodes")

LOCKED_GROUP_STATUSES = {"approved", "assigned_for_transport"}


def _normalize_shipment_record(rec: ShipmentRecord) -> PendingShipment:
    payload = rec.payload or {}
    cargo = payload.get("cargo") or {}
    pickup = payload.get("pickup") or {}
    dest = payload.get("destination") or {}
    p_coords = pickup.get("coords") or {"lat": 16.3422, "lng": 80.4914}
    d_coords = dest.get("coords") or {"lat": 16.5062, "lng": 80.6480}

    earliest = payload.get("earliest_pickup_iso") or (
        rec.created_at.isoformat() if rec.created_at else datetime.now(timezone.utc).isoformat()
    )
    latest = payload.get("deadline_iso") or earliest
    handling = payload.get("handling_requirements") or []
    if isinstance(handling, str):
        handling = [handling]
    priority = payload.get("priority") or ("urgent" if "urgent" in (payload.get("notes") or "").lower() else "normal")
    if priority not in ("normal", "high", "urgent"):
        priority = "normal"

    return PendingShipment(
        shipment_id=rec.shipment_id,
        business_id=rec.business_id,
        pickup_coords=GeoPoint(lat=float(p_coords["lat"]), lng=float(p_coords["lng"])),
        pickup_name=pickup.get("resolved_name") or pickup.get("village_or_town") or "",
        destination_coords=GeoPoint(lat=float(d_coords["lat"]), lng=float(d_coords["lng"])),
        destination_name=dest.get("resolved_name") or dest.get("village_or_town") or "",
        product_type=str(cargo.get("product_type") or "general_cargo"),
        quantity=float(cargo.get("quantity") or 1.0),
        unit=str(cargo.get("unit") or "pieces"),
        weight_kg=float(cargo.get("weight_kg") or 10.0),
        volume_cft=float(cargo.get("volume_cft") or 2.0),
        earliest_pickup_iso=earliest,
        latest_delivery_iso=latest,
        handling_requirements=list(handling),
        priority=priority,  # type: ignore[arg-type]
        status=rec.status,
    )


class Agent2Nodes:
    """Encapsulates all 7 LangGraph node functions with DB and settings injection."""

    def __init__(self, db: Session, settings: Agent2Settings | None = None):
        self.db = db
        self.settings = settings or get_agent2_settings()

    # ------------------------------------------------------------------
    # Node 1: Fetch Pending Shipments (PostgreSQL)
    # ------------------------------------------------------------------
    def fetch_pending_shipments(self, state: Agent2State) -> dict[str, Any]:
        cancelled_ids = set(state.get("cancelled_shipment_ids") or [])
        override = bool(state.get("agent6_override", False))
        requested_ids = set(state.get("requested_shipment_ids") or [])

        # Identify locked groups vs unassigned/re-evaluatable groups
        all_groups = self.db.query(ConsolidationGroup).all()
        locked_shipment_ids: set[str] = set()
        preserved_locked_ids: list[str] = []
        affected_group_ids: list[str] = []

        for grp in all_groups:
            if grp.status in ("cancelled", "rejected"):
                continue
            member_ids = {m.shipment_id for m in grp.shipments if m.status == "assigned"}
            if grp.status in LOCKED_GROUP_STATUSES and not override:
                preserved_locked_ids.append(grp.consolidation_id)
                locked_shipment_ids.update(member_ids)
                continue
            # If cancellation or re-evaluation affects this unlocked group, mark it for re-evaluation
            if cancelled_ids & member_ids or grp.status in ("pending_evaluation", "proposed"):
                affected_group_ids.append(grp.consolidation_id)

        # Mark cancelled shipments in DB if requested
        if cancelled_ids:
            for sid in cancelled_ids:
                rec = self.db.get(ShipmentRecord, sid)
                if rec:
                    rec.status = "cancelled"
            self.db.flush()

        # Query all validated shipments not locked into approved/assigned groups
        rows = (
            self.db.query(ShipmentRecord)
            .filter(ShipmentRecord.status == "validated")
            .all()
        )

        pending: list[dict[str, Any]] = []
        for row in rows:
            if row.shipment_id in cancelled_ids:
                continue
            if row.shipment_id in locked_shipment_ids:
                continue
            if requested_ids and row.shipment_id not in requested_ids:
                continue
            pending.append(_normalize_shipment_record(row).model_dump())

        return {
            "pending_shipments": pending,
            "affected_group_ids": affected_group_ids,
            "preserved_locked_group_ids": preserved_locked_ids,
        }

    # ------------------------------------------------------------------
    # Node 2: Spatial & Time-Window Clustering (PostGIS + OSRM + sklearn)
    # ------------------------------------------------------------------
    def spatial_time_clustering(self, state: Agent2State) -> dict[str, Any]:
        shipments = [PendingShipment(**s) for s in state.get("pending_shipments") or []]
        clusters, unclustered_ids = cluster_shipments_spatial_time(shipments, self.settings)
        return {
            "candidate_clusters": [c.model_dump() for c in clusters],
            "unclustered_shipment_ids": unclustered_ids,
        }

    # ------------------------------------------------------------------
    # Node 3: LLM Prompt 1 — Cargo Safety & Compatibility Evaluator
    # ------------------------------------------------------------------
    def cargo_safety_evaluator(self, state: Agent2State) -> dict[str, Any]:
        shipments_by_id = {
            s["shipment_id"]: PendingShipment(**s)
            for s in state.get("pending_shipments") or []
        }
        clusters = [CandidateCluster(**c) for c in state.get("candidate_clusters") or []]

        safety_by_cluster: dict[str, dict[str, Any]] = {}
        all_incompat: list[dict[str, str]] = []

        for clu in clusters:
            clu_shipments = [shipments_by_id[sid] for sid in clu.shipment_ids if sid in shipments_by_id]
            res = evaluate_cluster_safety_llm(clu.cluster_id, clu_shipments, self.settings)
            safety_by_cluster[clu.cluster_id] = res.model_dump()
            all_incompat.extend(p.model_dump() for p in res.incompatible_pairs)

        return {
            "safety_by_cluster": safety_by_cluster,
            "incompatible_pairs": all_incompat,
        }

    # ------------------------------------------------------------------
    # Node 4: Capacity & Load Optimizer (Google OR-Tools)
    # ------------------------------------------------------------------
    def capacity_load_optimizer(self, state: Agent2State) -> dict[str, Any]:
        shipments_by_id = {
            s["shipment_id"]: PendingShipment(**s)
            for s in state.get("pending_shipments") or []
        }
        clusters = [CandidateCluster(**c) for c in state.get("candidate_clusters") or []]
        safety_map = state.get("safety_by_cluster") or {}
        unclustered_ids = state.get("unclustered_shipment_ids") or []

        packed_groups: list[dict[str, Any]] = []
        ungrouped_raw: list[dict[str, Any]] = [
            {"shipment": shipments_by_id[sid].model_dump(), "reason_code": "no_compatible_corridor_cluster"}
            for sid in unclustered_ids
            if sid in shipments_by_id
        ]

        counter = 1
        for clu in clusters:
            s_data = safety_map.get(clu.cluster_id) or {}
            incompat = [IncompatiblePair(**p) for p in s_data.get("incompatible_pairs") or []]
            notes = list(s_data.get("loading_notes") or [])

            groups, rejected = pack_cluster_with_ortools(
                cluster=clu,
                shipments_by_id=shipments_by_id,
                incompatible_pairs=incompat,
                loading_notes=notes,
                group_counter_start=counter,
                settings=self.settings,
            )
            counter += len(groups)
            packed_groups.extend(g.model_dump() for g in groups)
            for s_obj, reason in rejected:
                ungrouped_raw.append({"shipment": s_obj.model_dump(), "reason_code": reason})

        return {
            "packed_groups": packed_groups,
            "ungrouped_shipments": ungrouped_raw,
        }

    # ------------------------------------------------------------------
    # Node 5: Cost & Wait-Time Evaluator
    # ------------------------------------------------------------------
    def cost_wait_evaluator(self, state: Agent2State) -> dict[str, Any]:
        shipments_by_id = {
            s["shipment_id"]: PendingShipment(**s)
            for s in state.get("pending_shipments") or []
        }
        packed = [PackedGroupCandidate(**g) for g in state.get("packed_groups") or []]
        ungrouped_pairs = [
            (PendingShipment(**u["shipment"]), u["reason_code"])
            for u in state.get("ungrouped_shipments") or []
        ]

        surviving, ungrouped_models, dissolved_ids = evaluate_costs_and_wait_times(
            packed_groups=packed,
            ungrouped_pairs=ungrouped_pairs,
            shipments_by_id=shipments_by_id,
            reference_time_iso=state.get("reference_time_iso"),
            settings=self.settings,
        )

        return {
            "packed_groups": [g.model_dump() for g in surviving],
            "ungrouped_shipments": [u.model_dump() for u in ungrouped_models],
            "dissolved_group_ids": dissolved_ids,
        }

    # ------------------------------------------------------------------
    # Node 6: LLM Prompt 2 — Proposal & Explanation Generator
    # ------------------------------------------------------------------
    def proposal_explanation_generator(self, state: Agent2State) -> dict[str, Any]:
        groups = [PackedGroupCandidate(**g) for g in state.get("packed_groups") or []]
        ungrouped = [UngroupedShipment(**u) for u in state.get("ungrouped_shipments") or []]

        exp = generate_proposals_llm(groups, ungrouped, self.settings)
        for g in groups:
            g.explanation = exp.group_explanations.get(g.consolidation_id, "")
        for u in ungrouped:
            u.reason_detail = exp.ungrouped_reasons.get(u.shipment_id, "")

        return {
            "packed_groups": [g.model_dump() for g in groups],
            "ungrouped_shipments": [u.model_dump() for u in ungrouped],
            "explanations": exp.model_dump(),
        }

    # ------------------------------------------------------------------
    # Node 7: Persist & Handoff to Agent 6
    # ------------------------------------------------------------------
    def persist_and_handoff(self, state: Agent2State) -> dict[str, Any]:
        shipments_by_id = {
            s["shipment_id"]: PendingShipment(**s)
            for s in state.get("pending_shipments") or []
        }
        groups = [PackedGroupCandidate(**g) for g in state.get("packed_groups") or []]
        ungrouped = [UngroupedShipment(**u) for u in state.get("ungrouped_shipments") or []]
        affected_ids = state.get("affected_group_ids") or []
        preserved_ids = state.get("preserved_locked_group_ids") or []
        dissolved_ids = list(state.get("dissolved_group_ids") or [])
        run_id = state.get("run_id") or "RUN_0001"
        run_suffix = run_id.replace("RUN_", "")[:6]
        for idx, g in enumerate(groups, start=1):
            g.consolidation_id = f"GRP_{run_suffix}_{idx:02d}"
            # Keep explanation's ID in sync if needed
            if f"GRP_{idx:04d}" in g.explanation:
                g.explanation = g.explanation.replace(f"GRP_{idx:04d}", g.consolidation_id)
        trigger = state.get("trigger") or "scheduled_batch"
        override = bool(state.get("agent6_override", False))

        # Cancel superseded unlocked groups from prior runs
        for old_gid in affected_ids:
            old_grp = self.db.get(ConsolidationGroup, old_gid)
            if old_grp and (old_grp.status not in LOCKED_GROUP_STATUSES or override):
                old_grp.status = "cancelled"
                for m in old_grp.shipments:
                    m.status = "cancelled"

        # Persist new proposed consolidation groups
        for g in groups:
            existing = self.db.get(ConsolidationGroup, g.consolidation_id)
            if existing and existing.status in LOCKED_GROUP_STATUSES and not override:
                continue

            members = [shipments_by_id[sid] for sid in g.shipment_ids if sid in shipments_by_id]
            centroid_lat = sum(m.pickup_coords.lat for m in members) / len(members) if members else None
            centroid_lng = sum(m.pickup_coords.lng for m in members) / len(members) if members else None

            if existing:
                db_grp = existing
                db_grp.shipments.clear()
                self.db.flush()
            else:
                db_grp = ConsolidationGroup(consolidation_id=g.consolidation_id)
                self.db.add(db_grp)

            db_grp.status = g.status
            db_grp.vehicle_tier = g.vehicle_tier
            db_grp.vehicle_capacity_kg = g.vehicle_capacity_kg
            db_grp.vehicle_capacity_cft = g.vehicle_capacity_cft
            db_grp.total_weight_kg = g.total_weight_kg
            db_grp.total_volume_cft = g.total_volume_cft
            db_grp.weight_utilization_pct = g.weight_utilization_pct
            db_grp.volume_utilization_pct = g.volume_utilization_pct
            db_grp.corridor_label = g.corridor_label
            db_grp.centroid_lat = centroid_lat
            db_grp.centroid_lng = centroid_lng
            db_grp.estimated_route_km = g.estimated_route_km
            db_grp.detour_km = g.detour_km
            db_grp.compatibility_score = g.compatibility_score
            db_grp.estimated_separate_cost = g.estimated_separate_cost
            db_grp.estimated_shared_cost = g.estimated_shared_cost
            db_grp.estimated_savings = g.estimated_savings
            db_grp.dispatch_recommendation = g.dispatch_recommendation
            db_grp.wait_until_iso = g.wait_until_iso
            db_grp.earliest_pickup_iso = g.earliest_pickup_iso
            db_grp.latest_delivery_iso = g.latest_delivery_iso
            db_grp.loading_notes = g.loading_notes
            db_grp.explanation = g.explanation
            db_grp.trigger_reason = trigger
            db_grp.agent6_override = override

            for idx, m in enumerate(members):
                db_grp.shipments.append(
                    ConsolidationGroupShipment(
                        consolidation_id=g.consolidation_id,
                        shipment_id=m.shipment_id,
                        business_id=m.business_id,
                        pickup_lat=m.pickup_coords.lat,
                        pickup_lng=m.pickup_coords.lng,
                        destination_lat=m.destination_coords.lat,
                        destination_lng=m.destination_coords.lng,
                        product_type=m.product_type,
                        quantity=m.quantity,
                        weight_kg=m.weight_kg,
                        volume_cft=m.volume_cft,
                        priority=m.priority,
                        earliest_pickup_iso=m.earliest_pickup_iso,
                        latest_delivery_iso=m.latest_delivery_iso,
                        handling_requirements=m.handling_requirements,
                        sequence_order=idx,
                        status="assigned",
                    )
                )

        now_iso = datetime.now(timezone.utc).isoformat()
        total_savings = round(sum(g.estimated_savings for g in groups), 2)
        payload = Agent6HandoffPayload(
            run_id=run_id,
            trigger=trigger,  # type: ignore[arg-type]
            generated_at_iso=now_iso,
            consolidated_groups=groups,
            ungrouped_shipments=ungrouped,
            dissolved_group_ids=dissolved_ids,
            preserved_locked_group_ids=preserved_ids,
            summary={
                "total_pending_evaluated": len(shipments_by_id),
                "total_groups_proposed": len(groups),
                "total_ungrouped": len(ungrouped),
                "total_estimated_savings_inr": total_savings,
            },
        )
        payload_dict = payload.model_dump(mode="json")

        # Emit to EventOutbox message queue for Agent 6
        self.db.add(
            EventOutbox(
                event_type="agent2.consolidation.proposed",
                aggregate_id=run_id,
                payload=payload_dict,
                status="queued",
            )
        )
        self.db.commit()

        # Optional webhook push to Agent 6
        if self.settings.agent6_webhook_url:
            try:
                with httpx.Client(timeout=self.settings.agent6_webhook_timeout_seconds) as client:
                    client.post(self.settings.agent6_webhook_url, json=payload_dict)
            except Exception as exc:
                logger.warning("Agent 6 webhook delivery failed (outbox still queued): %s", exc)

        return {"handoff_payload": payload_dict}
