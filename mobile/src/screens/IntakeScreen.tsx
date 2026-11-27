import React, { useState } from "react";
import {
  ActivityIndicator,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from "react-native";
import { DeviceGPS, FormDataPayload, InputMode } from "../types/shipment";

interface IntakeScreenProps {
  businessId: string;
  language: string;
  onChangeLanguage: (lang: string) => void;
  gps: DeviceGPS | null;
  isAtPickup: boolean;
  onToggleAtPickup: (val: boolean) => void;
  onRefreshGps: () => Promise<DeviceGPS | null>;
  isRecording: boolean;
  onStartRecording: () => void;
  onStopRecording: () => Promise<string | null>;
  isSubmitting: boolean;
  onSubmitIntake: (args: {
    inputMode: InputMode;
    rawText?: string;
    formData?: FormDataPayload;
    audioUri?: string;
  }) => void;
  prefillForm?: Record<string, unknown>;
}

export function IntakeScreen({
  businessId,
  language,
  onChangeLanguage,
  gps,
  isAtPickup,
  onToggleAtPickup,
  onRefreshGps,
  isRecording,
  onStartRecording,
  onStopRecording,
  isSubmitting,
  onSubmitIntake,
  prefillForm,
}: IntakeScreenProps) {
  const [mode, setMode] = useState<"chat" | "form">(
    prefillForm ? "form" : "chat"
  );
  const [rawText, setRawText] = useState(
    "Rendu wooden tables Vijayawada ki repu pampali"
  );

  // Quick Form state
  const [productType, setProductType] = useState(
    String(prefillForm?.product_type || "wooden_table")
  );
  const [quantity, setQuantity] = useState(
    String(prefillForm?.quantity || "2")
  );
  const [unit, setUnit] = useState(String(prefillForm?.unit || "pieces"));
  const [weightKg, setWeightKg] = useState(
    prefillForm?.weight_kg ? String(prefillForm.weight_kg) : ""
  );
  const [destinationText, setDestinationText] = useState(
    String(prefillForm?.destination_text || "Vijayawada")
  );
  const [deadlineHours, setDeadlineHours] = useState("24");

  const handleVoiceRelease = async () => {
    const uri = await onStopRecording();
    if (uri) {
      onSubmitIntake({
        inputMode: "voice",
        audioUri: uri,
        rawText: rawText.trim() || undefined,
      });
    }
  };

  const handleChatSend = () => {
    if (!rawText.trim()) return;
    onSubmitIntake({
      inputMode: "chat",
      rawText: rawText.trim(),
    });
  };

  const handleFormSend = () => {
    const hrs = Math.max(Number(deadlineHours) || 24, 1);
    const deadlineIso = new Date(Date.now() + hrs * 3600 * 1000).toISOString();
    onSubmitIntake({
      inputMode: "form",
      formData: {
        product_type: productType.trim(),
        quantity: Number(quantity) || 1,
        unit: unit.trim() || "pieces",
        weight_kg: weightKg ? Number(weightKg) : undefined,
        destination_text: destinationText.trim(),
        deadline_iso: deadlineIso,
      },
    });
  };

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Business & Language</Text>
        <Text style={styles.bizLabel}>
          Active Workshop: <Text style={styles.bold}>{businessId}</Text> (Pedakakani, Guntur)
        </Text>
        <View style={styles.langRow}>
          {[
            { code: "en", label: "English" },
            { code: "te-en", label: "Tenglish" },
            { code: "te", label: "Telugu" },
          ].map((l) => (
            <TouchableOpacity
              key={l.code}
              style={[styles.langChip, language === l.code && styles.langChipActive]}
              onPress={() => onChangeLanguage(l.code)}
            >
              <Text
                style={[
                  styles.langChipText,
                  language === l.code && styles.langChipTextActive,
                ]}
              >
                {l.label}
              </Text>
            </TouchableOpacity>
          ))}
        </View>
      </View>

      <View style={styles.card}>
        <View style={styles.gpsHeader}>
          <View style={{ flex: 1 }}>
            <Text style={styles.sectionTitle}>Use Current Location (Pickup)</Text>
            <Text style={styles.gpsMeta}>
              {gps
                ? `${gps.lat.toFixed(4)}, ${gps.lng.toFixed(4)} (±${gps.accuracy_meters}m)`
                : "GPS not captured"}
            </Text>
          </View>
          <Switch value={isAtPickup} onValueChange={onToggleAtPickup} />
        </View>
        <TouchableOpacity style={styles.gpsRefreshBtn} onPress={onRefreshGps}>
          <Text style={styles.gpsRefreshText}>Refresh GPS Coordinates</Text>
        </TouchableOpacity>
      </View>

      <View style={styles.toggleRow}>
        <TouchableOpacity
          style={[styles.toggleBtn, mode === "chat" && styles.toggleBtnActive]}
          onPress={() => setMode("chat")}
        >
          <Text
            style={[styles.toggleText, mode === "chat" && styles.toggleTextActive]}
          >
            Chat / Voice
          </Text>
        </TouchableOpacity>
        <TouchableOpacity
          style={[styles.toggleBtn, mode === "form" && styles.toggleBtnActive]}
          onPress={() => setMode("form")}
        >
          <Text
            style={[styles.toggleText, mode === "form" && styles.toggleTextActive]}
          >
            Quick Form
          </Text>
        </TouchableOpacity>
      </View>

      {mode === "chat" ? (
        <View style={styles.card}>
          <Text style={styles.sectionTitle}>Describe Your Shipment</Text>
          <Text style={styles.hint}>
            Type or hold the mic button in English, Telugu, or Tenglish.
          </Text>
          <TextInput
            style={styles.textArea}
            multiline
            numberOfLines={4}
            value={rawText}
            onChangeText={setRawText}
            placeholder="e.g., 2 wooden tables to Vijayawada tomorrow"
          />

          <TouchableOpacity
            style={[
              styles.voiceBtn,
              isRecording && styles.voiceBtnRecording,
            ]}
            onPressIn={onStartRecording}
            onPressOut={handleVoiceRelease}
            disabled={isSubmitting}
          >
            <Text style={styles.voiceBtnText}>
              {isRecording
                ? "Recording (.m4a 16kHz)... Release to Send"
                : "Hold to Record Voice Note"}
            </Text>
          </TouchableOpacity>

          <TouchableOpacity
            style={styles.primaryBtn}
            onPress={handleChatSend}
            disabled={isSubmitting || !rawText.trim()}
          >
            {isSubmitting ? (
              <ActivityIndicator color="#FFFFFF" />
            ) : (
              <Text style={styles.primaryBtnText}>Send Request to Agent 1</Text>
            )}
          </TouchableOpacity>
        </View>
      ) : (
        <View style={styles.card}>
          <Text style={styles.sectionTitle}>Quick Shipment Form</Text>

          <Text style={styles.fieldLabel}>Product Type</Text>
          <TextInput
            style={styles.input}
            value={productType}
            onChangeText={setProductType}
            placeholder="wooden_table, pickle_box, grain_sack"
          />

          <View style={styles.row2}>
            <View style={styles.half}>
              <Text style={styles.fieldLabel}>Quantity</Text>
              <TextInput
                style={styles.input}
                keyboardType="numeric"
                value={quantity}
                onChangeText={setQuantity}
              />
            </View>
            <View style={styles.half}>
              <Text style={styles.fieldLabel}>Unit</Text>
              <TextInput style={styles.input} value={unit} onChangeText={setUnit} />
            </View>
          </View>

          <View style={styles.row2}>
            <View style={styles.half}>
              <Text style={styles.fieldLabel}>Weight (kg, optional)</Text>
              <TextInput
                style={styles.input}
                keyboardType="numeric"
                value={weightKg}
                onChangeText={setWeightKg}
                placeholder="Auto-estimate"
              />
            </View>
            <View style={styles.half}>
              <Text style={styles.fieldLabel}>Deadline (hours)</Text>
              <TextInput
                style={styles.input}
                keyboardType="numeric"
                value={deadlineHours}
                onChangeText={setDeadlineHours}
              />
            </View>
          </View>

          <Text style={styles.fieldLabel}>Destination City / Village</Text>
          <TextInput
            style={styles.input}
            value={destinationText}
            onChangeText={setDestinationText}
            placeholder="Vijayawada, Guntur, Tenali..."
          />

          <TouchableOpacity
            style={styles.primaryBtn}
            onPress={handleFormSend}
            disabled={isSubmitting}
          >
            {isSubmitting ? (
              <ActivityIndicator color="#FFFFFF" />
            ) : (
              <Text style={styles.primaryBtnText}>Validate Shipment</Text>
            )}
          </TouchableOpacity>
        </View>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { paddingBottom: 32 },
  card: {
    backgroundColor: "#FFFFFF",
    borderRadius: 12,
    padding: 14,
    marginBottom: 12,
    borderWidth: 1,
    borderColor: "#E5E7EB",
  },
  sectionTitle: { fontSize: 15, fontWeight: "700", color: "#111827", marginBottom: 6 },
  bizLabel: { fontSize: 13, color: "#374151", marginBottom: 10 },
  bold: { fontWeight: "700", color: "#111827" },
  langRow: { flexDirection: "row", gap: 8 },
  langChip: {
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: 20,
    backgroundColor: "#F3F4F6",
  },
  langChipActive: { backgroundColor: "#0F766E" },
  langChipText: { fontSize: 12, fontWeight: "600", color: "#374151" },
  langChipTextActive: { color: "#FFFFFF" },
  gpsHeader: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  gpsMeta: { fontSize: 12, color: "#4B5563" },
  gpsRefreshBtn: {
    marginTop: 8,
    alignSelf: "flex-start",
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: 6,
    backgroundColor: "#EFF6FF",
  },
  gpsRefreshText: { fontSize: 12, fontWeight: "600", color: "#1D4ED8" },
  toggleRow: {
    flexDirection: "row",
    backgroundColor: "#E5E7EB",
    borderRadius: 10,
    padding: 3,
    marginBottom: 12,
  },
  toggleBtn: { flex: 1, paddingVertical: 8, alignItems: "center", borderRadius: 8 },
  toggleBtnActive: { backgroundColor: "#FFFFFF" },
  toggleText: { fontSize: 13, fontWeight: "600", color: "#4B5563" },
  toggleTextActive: { color: "#111827", fontWeight: "700" },
  hint: { fontSize: 12, color: "#6B7280", marginBottom: 8 },
  textArea: {
    borderWidth: 1,
    borderColor: "#D1D5DB",
    borderRadius: 8,
    padding: 10,
    minHeight: 88,
    textAlignVertical: "top",
    fontSize: 14,
    marginBottom: 12,
  },
  voiceBtn: {
    backgroundColor: "#DC2626",
    paddingVertical: 14,
    borderRadius: 10,
    alignItems: "center",
    marginBottom: 10,
  },
  voiceBtnRecording: { backgroundColor: "#991B1B" },
  voiceBtnText: { color: "#FFFFFF", fontWeight: "700", fontSize: 14 },
  primaryBtn: {
    backgroundColor: "#0F766E",
    paddingVertical: 14,
    borderRadius: 10,
    alignItems: "center",
    marginTop: 4,
  },
  primaryBtnText: { color: "#FFFFFF", fontWeight: "700", fontSize: 15 },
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
  row2: { flexDirection: "row", gap: 10 },
  half: { flex: 1 },
});
