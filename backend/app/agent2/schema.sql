-- PostgreSQL + PostGIS schema for Agent 2: Shipment Consolidation Agent
-- Assumes Agent 1's `shipments` table already exists.

CREATE EXTENSION IF NOT EXISTS postgis;

-- 1. Consolidation Groups
CREATE TABLE IF NOT EXISTS consolidation_groups (
    consolidation_id        VARCHAR(64) PRIMARY KEY,
    status                  VARCHAR(32) NOT NULL DEFAULT 'pending_evaluation'
                            CHECK (status IN (
                                'pending_evaluation',
                                'proposed',
                                'approved',
                                'rejected',
                                'assigned_for_transport',
                                'cancelled'
                            )),
    vehicle_tier            VARCHAR(64) NOT NULL,
    vehicle_capacity_kg     DOUBLE PRECISION NOT NULL CHECK (vehicle_capacity_kg > 0),
    vehicle_capacity_cft    DOUBLE PRECISION NOT NULL CHECK (vehicle_capacity_cft > 0),
    total_weight_kg         DOUBLE PRECISION NOT NULL DEFAULT 0,
    total_volume_cft        DOUBLE PRECISION NOT NULL DEFAULT 0,
    weight_utilization_pct  DOUBLE PRECISION NOT NULL DEFAULT 0,
    volume_utilization_pct  DOUBLE PRECISION NOT NULL DEFAULT 0,
    corridor_label          VARCHAR(200) NOT NULL DEFAULT '',
    corridor_centroid       GEOGRAPHY(POINT, 4326),
    estimated_route_km      DOUBLE PRECISION NOT NULL DEFAULT 0,
    detour_km               DOUBLE PRECISION NOT NULL DEFAULT 0,
    compatibility_score     DOUBLE PRECISION NOT NULL DEFAULT 0,
    estimated_separate_cost DOUBLE PRECISION NOT NULL DEFAULT 0,
    estimated_shared_cost   DOUBLE PRECISION NOT NULL DEFAULT 0,
    estimated_savings       DOUBLE PRECISION NOT NULL DEFAULT 0,
    dispatch_recommendation VARCHAR(32) NOT NULL DEFAULT 'dispatch_now'
                            CHECK (dispatch_recommendation IN ('dispatch_now', 'wait_for_more_shipments')),
    wait_until_iso          TIMESTAMPTZ NULL,
    earliest_pickup_iso     TIMESTAMPTZ NULL,
    latest_delivery_iso     TIMESTAMPTZ NULL,
    loading_notes           JSONB NOT NULL DEFAULT '[]'::jsonb,
    explanation             TEXT NOT NULL DEFAULT '',
    trigger_reason          VARCHAR(64) NOT NULL DEFAULT 'scheduled_batch',
    agent6_override         BOOLEAN NOT NULL DEFAULT FALSE,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_cg_status ON consolidation_groups (status);
CREATE INDEX IF NOT EXISTS idx_cg_centroid ON consolidation_groups USING GIST (corridor_centroid);

-- 2. Consolidation Group <-> Shipment Join Table
CREATE TABLE IF NOT EXISTS consolidation_group_shipments (
    id                      BIGSERIAL PRIMARY KEY,
    consolidation_id        VARCHAR(64) NOT NULL
                            REFERENCES consolidation_groups(consolidation_id) ON DELETE CASCADE,
    shipment_id             VARCHAR(64) NOT NULL,
    business_id             VARCHAR(64) NOT NULL,
    pickup_point            GEOGRAPHY(POINT, 4326),
    destination_point       GEOGRAPHY(POINT, 4326),
    product_type            VARCHAR(120) NOT NULL,
    quantity                DOUBLE PRECISION NOT NULL,
    weight_kg               DOUBLE PRECISION NOT NULL,
    volume_cft              DOUBLE PRECISION NOT NULL,
    priority                VARCHAR(32) NOT NULL DEFAULT 'normal',
    earliest_pickup_iso     TIMESTAMPTZ NULL,
    latest_delivery_iso     TIMESTAMPTZ NOT NULL,
    handling_requirements   JSONB NOT NULL DEFAULT '[]'::jsonb,
    sequence_order          INTEGER NOT NULL DEFAULT 0,
    status                  VARCHAR(32) NOT NULL DEFAULT 'assigned'
                            CHECK (status IN ('assigned', 'removed', 'cancelled')),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (consolidation_id, shipment_id)
);

CREATE INDEX IF NOT EXISTS idx_cgs_shipment_id ON consolidation_group_shipments (shipment_id);
CREATE INDEX IF NOT EXISTS idx_cgs_consolidation_id ON consolidation_group_shipments (consolidation_id);
CREATE INDEX IF NOT EXISTS idx_cgs_pickup_geo ON consolidation_group_shipments USING GIST (pickup_point);
CREATE INDEX IF NOT EXISTS idx_cgs_dest_geo ON consolidation_group_shipments USING GIST (destination_point);
