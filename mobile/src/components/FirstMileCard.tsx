import React from "react";
import { StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { FirstMileOption } from "../types/shipment";

const MODE_LABELS: Record<FirstMileOption["mode"], { label: string; color: string }> = {
  landmark_handoff: { label: "Highway Landmark", color: "#0F766E" },
  rtc_bus_cargo: { label: "APSRTC Bus Cargo", color: "#1D4ED8" },
  micro_hub: { label: "Village Micro-Hub", color: "#7C3AED" },
  india_post: { label: "India Post BO", color: "#B91C1C" },
};

const VEHICLE_LABELS: Record<FirstMileOption["max_vehicle_access"], string> = {
  two_wheeler: "2-Wheeler",
  auto_or_mini_truck: "Auto / Mini-Truck",
  large_truck: "Large Truck",
};

interface FirstMileCardProps {
  option: FirstMileOption;
  selected: boolean;
  onSelect: (opt: FirstMileOption) => void;
}

export function FirstMileCard({
  option,
  selected,
  onSelect,
}: FirstMileCardProps) {
  const modeMeta = MODE_LABELS[option.mode];

  return (
    <TouchableOpacity
      style={[styles.card, selected && styles.selectedCard]}
      onPress={() => onSelect(option)}
      activeOpacity={0.8}
    >
      <View style={styles.headerRow}>
        <View style={[styles.badge, { backgroundColor: modeMeta.color }]}>
          <Text style={styles.badgeText}>{modeMeta.label}</Text>
        </View>
        <Text style={styles.distance}>{option.distance_km.toFixed(2)} km</Text>
      </View>

      <Text style={styles.name}>{option.name}</Text>
      <Text style={styles.meta}>
        {option.mandal}, {option.district} • Lead time: ~{option.lead_time_minutes} min
      </Text>

      <View style={styles.footerRow}>
        <Text style={styles.accessBadge}>
          Access: {VEHICLE_LABELS[option.max_vehicle_access]}
        </Text>
        {selected && <Text style={styles.selectedTag}>Selected</Text>}
      </View>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: "#FFFFFF",
    borderRadius: 12,
    padding: 14,
    marginBottom: 10,
    borderWidth: 1.5,
    borderColor: "#E5E7EB",
  },
  selectedCard: {
    borderColor: "#059669",
    backgroundColor: "#ECFDF5",
  },
  headerRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 6,
  },
  badge: {
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 6,
  },
  badgeText: {
    color: "#FFFFFF",
    fontSize: 11,
    fontWeight: "700",
  },
  distance: {
    fontSize: 13,
    fontWeight: "700",
    color: "#374151",
  },
  name: {
    fontSize: 15,
    fontWeight: "700",
    color: "#111827",
    marginBottom: 3,
  },
  meta: {
    fontSize: 12,
    color: "#4B5563",
    marginBottom: 8,
  },
  footerRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  accessBadge: {
    fontSize: 12,
    fontWeight: "600",
    color: "#1F2937",
    backgroundColor: "#F3F4F6",
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 6,
  },
  selectedTag: {
    fontSize: 12,
    fontWeight: "700",
    color: "#059669",
  },
});
