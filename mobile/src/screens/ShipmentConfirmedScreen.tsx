import React from "react";
import {
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import { AgentResponse } from "../types/shipment";

interface ShipmentConfirmedScreenProps {
  agentResponse: AgentResponse;
  onNewShipment: () => void;
}

export function ShipmentConfirmedScreen({
  agentResponse,
  onNewShipment,
}: ShipmentConfirmedScreenProps) {
  const s = agentResponse.shipment;

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <View style={styles.successBanner}>
        <Text style={styles.successTitle}>Shipment Validated</Text>
        <Text style={styles.shipmentId}>{agentResponse.shipment_id}</Text>
        <Text style={styles.successSub}>
          Queued for Agent 2 (Route & Carrier Matching)
        </Text>
      </View>

      {s && (
        <View style={styles.card}>
          <Text style={styles.sectionTitle}>Validated Summary</Text>
          <Text style={styles.row}>
            Cargo: {s.cargo.quantity} {s.cargo.unit} {s.cargo.product_type} (
            {s.cargo.weight_kg} kg, {s.cargo.volume_cft} cft)
          </Text>
          <Text style={styles.row}>Pickup: {s.pickup.resolved_name}</Text>
          <Text style={styles.row}>
            Destination: {s.destination.resolved_name}
          </Text>
          <Text style={styles.row}>Deadline: {s.deadline_iso}</Text>
          {s.selected_first_mile && (
            <Text style={styles.row}>
              First-Mile Handoff: {s.selected_first_mile.name} (
              {s.selected_first_mile.handoff_type})
            </Text>
          )}
        </View>
      )}

      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Pydantic-Validated JSON</Text>
        <Text style={styles.jsonText}>
          {JSON.stringify(agentResponse.shipment, null, 2)}
        </Text>
      </View>

      <TouchableOpacity style={styles.primaryBtn} onPress={onNewShipment}>
        <Text style={styles.primaryBtnText}>Create Another Shipment</Text>
      </TouchableOpacity>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { paddingBottom: 32 },
  successBanner: {
    backgroundColor: "#065F46",
    borderRadius: 12,
    padding: 18,
    alignItems: "center",
    marginBottom: 12,
  },
  successTitle: { color: "#A7F3D0", fontSize: 13, fontWeight: "700" },
  shipmentId: {
    color: "#FFFFFF",
    fontSize: 22,
    fontWeight: "800",
    marginVertical: 4,
  },
  successSub: { color: "#D1FAE5", fontSize: 12 },
  card: {
    backgroundColor: "#FFFFFF",
    borderRadius: 12,
    padding: 14,
    marginBottom: 12,
    borderWidth: 1,
    borderColor: "#E5E7EB",
  },
  sectionTitle: { fontSize: 15, fontWeight: "700", color: "#111827", marginBottom: 8 },
  row: { fontSize: 13, color: "#374151", marginBottom: 4 },
  jsonText: {
    fontFamily: "monospace",
    fontSize: 11,
    color: "#1F2937",
    backgroundColor: "#F9FAFB",
    padding: 10,
    borderRadius: 8,
  },
  primaryBtn: {
    backgroundColor: "#0F766E",
    paddingVertical: 14,
    borderRadius: 10,
    alignItems: "center",
  },
  primaryBtnText: { color: "#FFFFFF", fontWeight: "700", fontSize: 15 },
});
