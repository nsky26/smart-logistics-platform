-- PostgreSQL + PostGIS schema for Agent 3: Transporter Discovery Agent

CREATE EXTENSION IF NOT EXISTS postgis;

-- 1. Transporters
CREATE TABLE IF NOT EXISTS transporters (
    transporter_id          VARCHAR(64) PRIMARY KEY,
    name                    VARCHAR(200) NOT NULL,
    operator_type           VARCHAR(48) NOT NULL
                            CHECK (operator_type IN (
                                'local_owner_driver',
                                'small_fleet_operator',
                                'local_broker_association',
                                'regional_ptl_ftl',
                                'national_ptl_ftl',
                                '3pl_api',
                                'ondc_lsp'
                            )),
    source_connector        VARCHAR(64) NOT NULL DEFAULT 'platform_registry',
    phone_number            VARCHAR(20) NOT NULL,
    whatsapp_number         VARCHAR(20),
    preferred_language      VARCHAR(16) NOT NULL DEFAULT 'te',
    home_village_or_town    VARCHAR(120) NOT NULL DEFAULT '',
    home_mandal             VARCHAR(120) NOT NULL DEFAULT '',
    home_district           VARCHAR(120) NOT NULL DEFAULT '',
    home_state              VARCHAR(120) NOT NULL DEFAULT 'Andhra Pradesh',
    base_location           GEOGRAPHY(POINT, 4326),
    service_radius_km       DOUBLE PRECISION NOT NULL DEFAULT 50.0,
    corridors_served        JSONB NOT NULL DEFAULT '[]'::jsonb,
    interstate_permitted    BOOLEAN NOT NULL DEFAULT FALSE,
    gstin                   VARCHAR(20),
    eway_bill_ready         BOOLEAN NOT NULL DEFAULT FALSE,
    pod_capabilities        JSONB NOT NULL DEFAULT '["photo", "otp"]'::jsonb,
    verification_status     VARCHAR(32) NOT NULL DEFAULT 'pending'
                            CHECK (verification_status IN ('verified', 'pending', 'rejected', 'suspended')),
    duplicate_flag          BOOLEAN NOT NULL DEFAULT FALSE,
    duplicate_reason        TEXT,
    active                  BOOLEAN NOT NULL DEFAULT TRUE,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_transporters_geo ON transporters USING GIST (base_location);
CREATE INDEX IF NOT EXISTS idx_transporters_phone ON transporters (phone_number);
CREATE INDEX IF NOT EXISTS idx_transporters_district ON transporters (home_district);
CREATE INDEX IF NOT EXISTS idx_transporters_status ON transporters (verification_status, active);

-- 2. Vehicles
CREATE TABLE IF NOT EXISTS vehicles (
    vehicle_id              VARCHAR(64) PRIMARY KEY,
    transporter_id          VARCHAR(64) NOT NULL
                            REFERENCES transporters(transporter_id) ON DELETE CASCADE,
    registration_number     VARCHAR(32) NOT NULL,
    vehicle_type            VARCHAR(48) NOT NULL
                            CHECK (vehicle_type IN (
                                'auto_cargo',
                                'tata_ace',
                                'mini_truck',
                                'pickup_lcv',
                                'eicher_14ft',
                                'eicher_19ft',
                                'hgv_truck',
                                'reefer_van'
                            )),
    body_type               VARCHAR(32) NOT NULL
                            CHECK (body_type IN ('open', 'covered', 'ventilated', 'refrigerated')),
    payload_capacity_kg     DOUBLE PRECISION NOT NULL CHECK (payload_capacity_kg > 0),
    volume_capacity_cft     DOUBLE PRECISION NOT NULL CHECK (volume_capacity_cft > 0),
    accepted_cargo_types    JSONB NOT NULL DEFAULT '["general"]'::jsonb,
    prohibited_cargo_types  JSONB NOT NULL DEFAULT '[]'::jsonb,
    road_class_capability   VARCHAR(32) NOT NULL DEFAULT 'rural_paved'
                            CHECK (road_class_capability IN ('village_unpaved', 'rural_paved', 'town_hub_road', 'highway_only')),
    max_width_meters        DOUBLE PRECISION NOT NULL DEFAULT 2.1,
    monsoon_capable         BOOLEAN NOT NULL DEFAULT TRUE,
    ghat_capable            BOOLEAN NOT NULL DEFAULT TRUE,
    current_location        GEOGRAPHY(POINT, 4326),
    is_backhaul_available   BOOLEAN NOT NULL DEFAULT FALSE,
    backhaul_corridor       VARCHAR(160),
    active                  BOOLEAN NOT NULL DEFAULT TRUE,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_vehicles_transporter ON vehicles (transporter_id);
CREATE INDEX IF NOT EXISTS idx_vehicles_reg ON vehicles (registration_number);
CREATE INDEX IF NOT EXISTS idx_vehicles_geo ON vehicles USING GIST (current_location);

-- 3. Transporter Documents
CREATE TABLE IF NOT EXISTS transporter_documents (
    document_id             VARCHAR(64) PRIMARY KEY,
    transporter_id          VARCHAR(64) NOT NULL
                            REFERENCES transporters(transporter_id) ON DELETE CASCADE,
    vehicle_id              VARCHAR(64)
                            REFERENCES vehicles(vehicle_id) ON DELETE CASCADE,
    doc_type                VARCHAR(32) NOT NULL
                            CHECK (doc_type IN (
                                'rc',
                                'driving_licence',
                                'goods_carriage_permit',
                                'fitness_certificate',
                                'motor_insurance',
                                'puc',
                                'gst_certificate',
                                'interstate_permit'
                            )),
    document_number         VARCHAR(64) NOT NULL,
    verified_status         VARCHAR(32) NOT NULL DEFAULT 'unverified'
                            CHECK (verified_status IN ('verified', 'unverified', 'expired', 'rejected', 'unclear')),
    is_self_declared        BOOLEAN NOT NULL DEFAULT TRUE,
    issued_at               TIMESTAMPTZ,
    expires_at              TIMESTAMPTZ,
    verified_by             VARCHAR(64),
    verified_at             TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_tdocs_transporter ON transporter_documents (transporter_id);
CREATE INDEX IF NOT EXISTS idx_tdocs_vehicle ON transporter_documents (vehicle_id);
CREATE INDEX IF NOT EXISTS idx_tdocs_expiry ON transporter_documents (expires_at);

-- 4. Availability Requests (Idempotent Outreach)
CREATE TABLE IF NOT EXISTS availability_requests (
    request_id              VARCHAR(64) PRIMARY KEY,
    discovery_run_id        VARCHAR(64) NOT NULL,
    leg_id                  VARCHAR(64) NOT NULL DEFAULT 'LEG_1',
    transporter_id          VARCHAR(64) NOT NULL
                            REFERENCES transporters(transporter_id) ON DELETE CASCADE,
    vehicle_id              VARCHAR(64),
    channel                 VARCHAR(32) NOT NULL
                            CHECK (channel IN ('api', 'transporter_app', 'whatsapp', 'sms', 'operator_phone')),
    idempotency_key         VARCHAR(128) NOT NULL UNIQUE,
    status                  VARCHAR(32) NOT NULL DEFAULT 'sent'
                            CHECK (status IN ('sent', 'responded', 'timed_out', 'failed', 'cancelled')),
    negotiation_round       INTEGER NOT NULL DEFAULT 1,
    outbound_payload        JSONB NOT NULL DEFAULT '{}'::jsonb,
    sent_at                 TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at              TIMESTAMPTZ NOT NULL,
    responded_at            TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_avail_req_run ON availability_requests (discovery_run_id);
CREATE INDEX IF NOT EXISTS idx_avail_req_transporter ON availability_requests (transporter_id);

-- 5. Quotations
CREATE TABLE IF NOT EXISTS quotations (
    quote_id                VARCHAR(64) PRIMARY KEY,
    discovery_run_id        VARCHAR(64) NOT NULL,
    request_id              VARCHAR(64)
                            REFERENCES availability_requests(request_id) ON DELETE SET NULL,
    leg_id                  VARCHAR(64) NOT NULL DEFAULT 'LEG_1',
    transporter_id          VARCHAR(64) NOT NULL
                            REFERENCES transporters(transporter_id) ON DELETE CASCADE,
    vehicle_id              VARCHAR(64),
    source_channel          VARCHAR(32) NOT NULL DEFAULT 'whatsapp',
    raw_reply_text          TEXT,
    raw_language            VARCHAR(16),
    parsed_quote_json       JSONB NOT NULL DEFAULT '{}'::jsonb,
    cost_breakdown_json     JSONB NOT NULL DEFAULT '{}'::jsonb,
    total_landed_cost_inr   DOUBLE PRECISION,
    pickup_eta_iso          TIMESTAMPTZ,
    valid_until_iso         TIMESTAMPTZ NOT NULL,
    negotiation_round       INTEGER NOT NULL DEFAULT 1,
    transporter_confirmed   BOOLEAN NOT NULL DEFAULT FALSE,
    is_anomalous            BOOLEAN NOT NULL DEFAULT FALSE,
    anomaly_flags           JSONB NOT NULL DEFAULT '[]'::jsonb,
    status                  VARCHAR(32) NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active', 'expired', 'needs_clarification', 'cancelled', 'superseded')),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_quotes_run ON quotations (discovery_run_id);
CREATE INDEX IF NOT EXISTS idx_quotes_transporter ON quotations (transporter_id);
CREATE INDEX IF NOT EXISTS idx_quotes_status ON quotations (status);

-- 6. Reliability Metrics
CREATE TABLE IF NOT EXISTS reliability_metrics (
    transporter_id          VARCHAR(64) PRIMARY KEY
                            REFERENCES transporters(transporter_id) ON DELETE CASCADE,
    completed_trips         INTEGER NOT NULL DEFAULT 0,
    cancelled_trips         INTEGER NOT NULL DEFAULT 0,
    on_time_pickup_rate     DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    on_time_delivery_rate   DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    completion_rate         DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    cancellation_rate       DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    damage_complaint_count  INTEGER NOT NULL DEFAULT 0,
    avg_response_minutes    DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    last_cancellation_reason TEXT,
    history_status          VARCHAR(32) NOT NULL DEFAULT 'insufficient_history'
                            CHECK (history_status IN ('insufficient_history', 'established')),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 7. Discovery Runs (Audit + Agent 6 Handoff)
CREATE TABLE IF NOT EXISTS discovery_runs (
    run_id                  VARCHAR(64) PRIMARY KEY,
    request_type            VARCHAR(32) NOT NULL
                            CHECK (request_type IN ('single_shipment', 'consolidation_group', 'cancellation_replacement')),
    reference_id            VARCHAR(64) NOT NULL,
    status                  VARCHAR(32) NOT NULL
                            CHECK (status IN (
                                'verified_options_found',
                                'no_verified_transporter_available',
                                'clarification_required',
                                'escalated_to_operator'
                            )),
    geo_search_level        VARCHAR(32) NOT NULL DEFAULT 'village',
    is_multi_leg            BOOLEAN NOT NULL DEFAULT FALSE,
    escalation_required     BOOLEAN NOT NULL DEFAULT FALSE,
    escalation_reasons      JSONB NOT NULL DEFAULT '[]'::jsonb,
    masked_input_summary    JSONB NOT NULL DEFAULT '{}'::jsonb,
    handoff_payload         JSONB NOT NULL DEFAULT '{}'::jsonb,
    audit_log               JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_disc_runs_ref ON discovery_runs (reference_id);
CREATE INDEX IF NOT EXISTS idx_disc_runs_status ON discovery_runs (status);
