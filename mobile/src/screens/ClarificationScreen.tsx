import React, { useState } from "react";
import {
  ActivityIndicator,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from "react-native";
import { FirstMileCard } from "../components/FirstMileCard";
import {
  AgentResponse,
  ClarifyRequestPayload,
  FirstMileOption,
  SelectedFirstMile,
} from "../types/shipment";

interface ClarificationScreenProps {
  agentResponse: AgentResponse;
  isSubmitting: boolean;
  onSubmitClarify: (payload: Omit<ClarifyRequestPayload, "session_id" | "client_request_id">) => void;
  onReset: () => void;
}

export function ClarificationScreen({
  agentResponse,
  isSubmitting,
  onSubmitClarify,
  onReset,
}: ClarificationScreenProps) {
  const est = agentResponse.estimated_fields || {};
  const [weightKg, setWeightKg] = useState(
    est.weight_kg ? String(est.weight_kg) : ""
  );
  const [replyText, setReplyText] = useState("");
  const [selectedOption, setSelectedOption] = useState<FirstMileOption | null>(
    agentResponse.first_mile_options[0] ?? null
  );
  const [useCustomLandmark, setUseCustomLandmark] = useState(false);
  const [customName, setCustomName] = useState("");
  const [driverInstructions, setDriverInstructions] = useState("");

  const handleConfirm = () => {
    let selectedFirstMile: SelectedFirstMile | undefined;

    if (useCustomLandmark && customName.trim()) {
      selectedFirstMile = {
        source: "custom_text",
        name: customName.trim(),
        max_vehicle_access: "auto_or_mini_truck",
        handoff_type: "custom_landmark_handoff",
        lead_time_minutes: 20,
        driver_instructions: driverInstructions.trim() || undefined,
      };
    } else if (selectedOption) {
      selectedFirstMile = {
        source: "suggested",
        option_id: selectedOption.option_id,
        name: selectedOption.name,
        mandal: selectedOption.mandal,
        district: selectedOption.district,
        coords: selectedOption.coords,
        max_vehicle_access: selectedOption.max_vehicle_access,
        handoff_type: selectedOption.handoff_type,
        lead_time_minutes: selectedOption.lead_time_minutes,
        contact_phone: selectedOption.contact_phone,
        driver_instructions: driverInstructions.trim() || undefined,
      };
    }

    onSubmitClarify({
      reply_text: replyText.trim() || undefined,
      confirmed_fields: weightKg ? { weight_kg: Number(weightKg) } : undefined,
      selected_first_mile: selectedFirstMile,
    });
  };

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <View style={styles.agentBubble}>
        <Text style={styles.turnBadge}>
          Clarification Turn {agentResponse.clarification_turn} / 2
        </Text>
        {agentResponse.transcript ? (
          <Text style={styles.transcript}>
            Transcript: "{agentResponse.transcript}"
          </Text>
        ) : null}
        <Text style={styles.question}>{agentResponse.question}</Text>
      </View>

      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Estimated Cargo (Tap to Edit)</Text>
        <Text style={styles.estMeta}>
          {String(est.quantity ?? "?")} {String(est.unit ?? "")} of{" "}
          {String(est.product_type ?? "cargo").replace(/_/g, " ")} •{" "}
          {String(est.destination_text ?? "Destination pending")}
        </Text>
        <Text style={styles.fieldLabel}>Confirmed Weight (kg)</Text>
        <TextInput
          style={styles.input}
          keyboardType="numeric"
          value={weightKg}
          onChangeText={setWeightKg}
          placeholder="Enter weight in kg"
        />
        <Text style={styles.fieldLabel}>Additional Reply (optional)</Text>
        <TextInput
          style={styles.input}
          value={replyText}
          onChangeText={setReplyText}
          placeholder="e.g., deliver to Vijayawada by tomorrow"
        />
      </View>

      {(agentResponse.first_mile_options.length > 0 ||
        agentResponse.allow_custom_landmark) && (
        <View style={styles.card}>
          <Text style={styles.sectionTitle}>
            Select First-Mile Handoff Point
          </Text>

          {agentResponse.excluded_modes.map((ex, idx) => (
            <View key={idx} style={styles.excludedNote}>
              <Text style={styles.excludedText}>{ex.reason}</Text>
            </View>
          ))}

          {!useCustomLandmark &&
            agentResponse.first_mile_options.map((opt) => (
              <FirstMileCard
                key={opt.option_id}
                option={opt}
                selected={selectedOption?.option_id === opt.option_id}
                onSelect={(o) => {
                  setSelectedOption(o);
                  setUseCustomLandmark(false);
                }}
              />
            ))}

          {agentResponse.allow_custom_landmark && (
            <TouchableOpacity
              style={styles.customToggle}
              onPress={() => setUseCustomLandmark((v) => !v)}
            >
              <Text style={styles.customToggleText}>
                {useCustomLandmark
                  ? "Choose from Suggested Landmarks"
                  : "+ Enter Custom Landmark / Pin"}
              </Text>
            </TouchableOpacity>
          )}

          {useCustomLandmark && (
            <View style={{ marginTop: 8 }}>
              <Text style={styles.fieldLabel}>Custom Landmark Name</Text>
              <TextInput
                style={styles.input}
                value={customName}
                onChangeText={setCustomName}
                placeholder="e.g., Pedakakani Flyover Junction"
              />
            </View>
          )}

          <Text style={styles.fieldLabel}>Driver Instructions (optional)</Text>
          <TextInput
            style={styles.input}
            value={driverInstructions}
            onChangeText={setDriverInstructions}
            placeholder="Call 15 mins before reaching landmark"
          />
        </View>
      )}

      <TouchableOpacity
        style={styles.primaryBtn}
        onPress={handleConfirm}
        disabled={isSubmitting}
      >
        {isSubmitting ? (
          <ActivityIndicator color="#FFFFFF" />
        ) : (
          <Text style={styles.primaryBtnText}>Confirm & Validate Shipment</Text>
        )}
      </TouchableOpacity>

      <TouchableOpacity style={styles.cancelBtn} onPress={onReset}>
        <Text style={styles.cancelBtnText}>Start Over</Text>
      </TouchableOpacity>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { paddingBottom: 32 },
  agentBubble: {
    backgroundColor: "#ECFDF5",
    borderColor: "#10B981",
    borderWidth: 1,
    borderRadius: 12,
    padding: 14,
    marginBottom: 12,
  },
  turnBadge: {
    fontSize: 11,
    fontWeight: "700",
    color: "#047857",
    marginBottom: 4,
    textTransform: "uppercase",
  },
  transcript: {
    fontSize: 12,
    fontStyle: "italic",
    color: "#374151",
    marginBottom: 6,
  },
  question: { fontSize: 14, color: "#111827", lineHeight: 20 },
  card: {
    backgroundColor: "#FFFFFF",
    borderRadius: 12,
    padding: 14,
    marginBottom: 12,
    borderWidth: 1,
    borderColor: "#E5E7EB",
  },
  sectionTitle: { fontSize: 15, fontWeight: "700", color: "#111827", marginBottom: 6 },
  estMeta: { fontSize: 13, color: "#374151", marginBottom: 10 },
  fieldLabel: { fontSize: 12, fontWeight: "600", color: "#374151", marginBottom: 4 },
  input: {
    borderWidth: 1,
    borderColor: "#D1D5DB",
    borderRadius: 8,
    paddingHorizontal: 10,
    paddingVertical: 8,
    fontSize: 14,
    marginBottom: 10,
  },
  excludedNote: {
    backgroundColor: "#FEF2F2",
    borderColor: "#FCA5A5",
    borderWidth: 1,
    borderRadius: 8,
    padding: 8,
    marginBottom: 10,
  },
  excludedText: { fontSize: 12, color: "#991B1B" },
  customToggle: {
    paddingVertical: 8,
    alignItems: "center",
    borderRadius: 8,
    backgroundColor: "#F3F4F6",
    marginBottom: 8,
  },
  customToggleText: { fontSize: 13, fontWeight: "600", color: "#1D4ED8" },
  primaryBtn: {
    backgroundColor: "#0F766E",
    paddingVertical: 14,
    borderRadius: 10,
    alignItems: "center",
  },
  primaryBtnText: { color: "#FFFFFF", fontWeight: "700", fontSize: 15 },
  cancelBtn: { paddingVertical: 12, alignItems: "center", marginTop: 6 },
  cancelBtnText: { fontSize: 13, color: "#6B7280", fontWeight: "600" },
});
