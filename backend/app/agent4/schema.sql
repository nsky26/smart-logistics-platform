-- PostgreSQL + PostGIS schema for Agent 4: Route Optimisation Agent

CREATE EXTENSION IF NOT EXISTS postgis;

-- 1. Routes (Primary & alternative route plans produced by Agent 4)
CREATE TABLE IF NOT EXISTS routes (
    route_id                    VARCHAR(64) PRIMARY KEY,
    reference_id                VARCHAR(64) NOT NULL,  -- consolidation_id or shipment_id from Agent 2
    vehicle_id                  VARCHAR(64),
    transporter_id              VARCHAR(64),
    vehicle_type                VARCHAR(48),
    status                      VARCHAR(48) NOT NULL DEFAULT 'proposed'
                                CHECK (status IN (
                                    'proposed',
                                    'disambiguation_required',
                                    'infeasible',
                                    'approved',
                                    'active',
                                    'reoptimized',
                                    'diverted_breakdown',
                                    'completed',
                                    'cancelled'
                                )),
    selected_strategy           VARCHAR(48) NOT NULL DEFAULT 'best_road_accessibility'
                                CHECK (selected_strategy IN (
                                    'shortest_distance',
                                    'fastest_time',
                                    'lowest_cost',
                                    'best_road_accessibility'
                                )),
    is_multi_leg                BOOLEAN NOT NULL DEFAULT FALSE,
    total_distance_km           DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    estimated_driving_minutes   DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    estimated_operational_minutes DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    estimated_total_minutes     DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    estimated_fuel_liters       DOUBLE PRECISION,
    estimated_fuel_cost_inr     DOUBLE PRECISION,
    estimated_toll_inr          DOUBLE PRECISION,
    toll_inclusion_status       VARCHAR(24) NOT NULL DEFAULT 'unknown'
                                CHECK (toll_inclusion_status IN ('included', 'excluded', 'unknown')),
    requires_local_confirmation BOOLEAN NOT NULL DEFAULT FALSE,
    data_freshness              VARCHAR(24) NOT NULL DEFAULT 'fresh'
                                CHECK (data_freshness IN ('fresh', 'stale', 'offline_fallback')),
    location_status             VARCHAR(24) NOT NULL DEFAULT 'unknown'
                                CHECK (location_status IN ('live', 'stale', 'unknown')),
    last_known_location         GEOGRAPHY(POINT, 4326),
    last_known_location_ts      TIMESTAMPTZ,
    alternatives_json           JSONB NOT NULL DEFAULT '[]'::jsonb,
    warnings_json               JSONB NOT NULL DEFAULT '[]'::jsonb,
    explanation                 TEXT NOT NULL DEFAULT '',
    handoff_agent5_payload      JSONB NOT NULL DEFAULT '{}'::jsonb,
    handoff_agent6_payload      JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_routes_reference ON routes (reference_id);
CREATE INDEX IF NOT EXISTS idx_routes_status ON routes (status);
CREATE INDEX IF NOT EXISTS idx_routes_last_known_geo ON routes USING GIST (last_known_location);

-- 2. Route Stops (Ordered stop-by-stop sequence with ETAs & dynamic capacity)
CREATE TABLE IF NOT EXISTS route_stops (
    stop_id                     VARCHAR(64) PRIMARY KEY,
    route_id                    VARCHAR(64) NOT NULL
                                REFERENCES routes(route_id) ON DELETE CASCADE,
    stop_sequence               INTEGER NOT NULL,
    stop_type                   VARCHAR(32) NOT NULL
                                CHECK (stop_type IN (
                                    'depot_start',
                                    'pickup',
                                    'delivery',
                                    'collection_hub',
                                    'regional_hub',
                                    'transfer_hub',
                                    'return_depot'
                                )),
    shipment_id                 VARCHAR(64),
    location_name               VARCHAR(200) NOT NULL,
    village_or_town             VARCHAR(120) NOT NULL DEFAULT '',
    mandal                      VARCHAR(120) NOT NULL DEFAULT '',
    district                    VARCHAR(120) NOT NULL DEFAULT '',
    state                       VARCHAR(120) NOT NULL DEFAULT 'Andhra Pradesh',
    pin_code                    VARCHAR(12),
    coordinates                 GEOGRAPHY(POINT, 4326) NOT NULL,
    road_class                  VARCHAR(32) NOT NULL DEFAULT 'rural_paved',
    requires_local_confirmation BOOLEAN NOT NULL DEFAULT FALSE,
    earliest_window_iso         TIMESTAMPTZ,
    latest_window_iso           TIMESTAMPTZ,
    estimated_arrival_iso       TIMESTAMPTZ,
    estimated_departure_iso     TIMESTAMPTZ,
    driving_minutes_from_prev   DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    operational_minutes         DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    distance_from_prev_km       DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    weight_delta_kg             DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    volume_delta_cft            DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    remaining_weight_cap_kg     DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    remaining_volume_cap_cft    DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    status                      VARCHAR(32) NOT NULL DEFAULT 'planned'
                                CHECK (status IN ('planned', 'arrived', 'completed', 'skipped', 'cancelled'))
);

CREATE INDEX IF NOT EXISTS idx_route_stops_route_seq ON route_stops (route_id, stop_sequence);
CREATE INDEX IF NOT EXISTS idx_route_stops_geo ON route_stops USING GIST (coordinates);

-- 3. Route Revisions (Audit trail for dynamic re-optimization, cancellations, breakdowns)
CREATE TABLE IF NOT EXISTS route_revisions (
    revision_id                 VARCHAR(64) PRIMARY KEY,
    route_id                    VARCHAR(64) NOT NULL
                                REFERENCES routes(route_id) ON DELETE CASCADE,
    revision_number             INTEGER NOT NULL,
    trigger_type                VARCHAR(48) NOT NULL
                                CHECK (trigger_type IN (
                                    'initial_optimization',
                                    'road_closure',
                                    'heavy_traffic',
                                    'pickup_delivery_change',
                                    'shipment_addition',
                                    'shipment_cancellation',
                                    'deadline_change',
                                    'gps_signal_loss',
                                    'vehicle_breakdown'
                                )),
    revision_reason             TEXT NOT NULL,
    previous_distance_km        DOUBLE PRECISION,
    revised_distance_km         DOUBLE PRECISION,
    previous_eta_minutes        DOUBLE PRECISION,
    revised_eta_minutes         DOUBLE PRECISION,
    actual_elapsed_minutes      DOUBLE PRECISION,
    deviation_minutes           DOUBLE PRECISION,
    location_status             VARCHAR(24) NOT NULL DEFAULT 'unknown',
    snapshot_json               JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_route_revisions_route ON route_revisions (route_id, revision_number);

-- 4. Road Restriction Cache (Bridges, narrow village roads, heavy-vehicle timings, seasonal closures)
CREATE TABLE IF NOT EXISTS road_restriction_cache (
    restriction_id              VARCHAR(64) PRIMARY KEY,
    corridor_or_place_key       VARCHAR(160) NOT NULL,
    district                    VARCHAR(120) NOT NULL DEFAULT '',
    state                       VARCHAR(120) NOT NULL DEFAULT 'Andhra Pradesh',
    location_point              GEOGRAPHY(POINT, 4326),
    radius_km                   DOUBLE PRECISION NOT NULL DEFAULT 2.0,
    road_class                  VARCHAR(32) NOT NULL DEFAULT 'rural_paved',
    max_width_meters            DOUBLE PRECISION,
    max_weight_kg               DOUBLE PRECISION,
    max_height_meters           DOUBLE PRECISION,
    heavy_vehicle_restricted_hours VARCHAR(64),
    seasonal_status             VARCHAR(32) NOT NULL DEFAULT 'unknown'
                                CHECK (seasonal_status IN ('clear', 'monsoon_flood_risk', 'landslide_risk', 'market_congestion', 'closed', 'unknown')),
    is_passable                 BOOLEAN,
    requires_local_confirmation BOOLEAN NOT NULL DEFAULT TRUE,
    source                      VARCHAR(64) NOT NULL DEFAULT 'local_advisory',
    notes                       TEXT NOT NULL DEFAULT '',
    valid_until                 TIMESTAMPTZ,
    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_road_restriction_key ON road_restriction_cache (corridor_or_place_key);
CREATE INDEX IF NOT EXISTS idx_road_restriction_geo ON road_restriction_cache USING GIST (location_point);

-- 5. Route History (Estimated vs Actual performance & deviations for learning/audit)
CREATE TABLE IF NOT EXISTS route_history (
    history_id                  VARCHAR(64) PRIMARY KEY,
    route_id                    VARCHAR(64) NOT NULL
                                REFERENCES routes(route_id) ON DELETE CASCADE,
    reference_id                VARCHAR(64) NOT NULL,
    event_type                  VARCHAR(48) NOT NULL,
    estimated_distance_km       DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    actual_distance_km          DOUBLE PRECISION,
    estimated_duration_minutes  DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    actual_duration_minutes     DOUBLE PRECISION,
    deviation_minutes           DOUBLE PRECISION,
    notes                       TEXT NOT NULL DEFAULT '',
    recorded_at                 TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_route_history_route ON route_history (route_id, recorded_at);
