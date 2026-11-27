import React, { useCallback, useEffect, useState } from "react";
import { Alert, SafeAreaView, StyleSheet, Text, View } from "react-native";
import NetInfo from "@react-native-community/netinfo";
import { QueryClient, QueryClientProvider, useMutation } from "@tanstack/react-query";
import { StatusBar } from "expo-status-bar";
import { OfflineBanner } from "./src/components/OfflineBanner";
import { usePickupLocation } from "./src/hooks/usePickupLocation";
import { useVoiceRecorder } from "./src/hooks/useVoiceRecorder";
import { ClarificationScreen } from "./src/screens/ClarificationScreen";
import { IntakeScreen } from "./src/screens/IntakeScreen";
import { ShipmentConfirmedScreen } from "./src/screens/ShipmentConfirmedScreen";
import {
  submitClarification,
  submitIntakeJson,
  submitIntakeVoice,
} from "./src/services/api";
import {
  enqueueOfflineDraft,
  getOfflineDrafts,
  syncOfflineDrafts,
} from "./src/services/offlineQueue";
import {
  AgentResponse,
  ClarifyRequestPayload,
  FormDataPayload,
  InputMode,
  IntakeRequestPayload,
} from "./src/types/shipment";

const queryClient = new QueryClient();

function makeId(prefix: string): string {
  return `${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

function Agent1AppShell() {
  const [businessId] = useState("BUS_042");
  const [language, setLanguage] = useState("te-en");
  const [sessionId, setSessionId] = useState(() => makeId("sess"));
  const [agentResponse, setAgentResponse] = useState<AgentResponse | null>(null);
  const [isConnected, setIsConnected] = useState(true);
  const [queuedCount, setQueuedCount] = useState(0);

  const { isAtPickup, gps, captureLocation, toggleIsAtPickup } =
    usePickupLocation();
  const { isRecording, startRecording, stopRecording } = useVoiceRecorder();

  const handleSyncNow = useCallback(async () => {
    const res = await syncOfflineDrafts();
    const remaining = await getOfflineDrafts();
    setQueuedCount(remaining.length);
    if (res.syncedCount > 0 && res.responses.length > 0) {
      setAgentResponse(res.responses[res.responses.length - 1]);
    }
  }, []);

  useEffect(() => {
    getOfflineDrafts().then((d) => setQueuedCount(d.length));
    const unsub = NetInfo.addEventListener((state) => {
      const online = Boolean(state.isConnected ?? true);
      setIsConnected(online);
      if (online) {
        handleSyncNow();
      }
    });
    return () => unsub();
  }, [handleSyncNow]);

  const intakeMutation = useMutation({
    mutationFn: async (args: {
      inputMode: InputMode;
      rawText?: string;
      formData?: FormDataPayload;
      audioUri?: string;
    }) => {
      const freshGps = (await captureLocation()) || gps || undefined;
      const payload: IntakeRequestPayload = {
        session_id: sessionId,
        client_request_id: makeId("req"),
        business_id: businessId,
        preferred_language: language,
        input_mode: args.inputMode,
        timestamp_utc: new Date().toISOString(),
        device_gps: freshGps,
        raw_text: args.rawText,
        form_data: args.formData,
      };

      if (!isConnected) {
        const updated = await enqueueOfflineDraft({
          id: payload.client_request_id,
          created_at: payload.timestamp_utc,
          payload,
          audio_uri: args.audioUri,
        });
        setQueuedCount(updated.length);
        Alert.alert(
          "Saved Offline",
          "No internet connection. Your shipment draft is queued and will auto-sync."
        );
        return null;
      }

      if (args.audioUri) {
        return submitIntakeVoice(payload, args.audioUri);
      }
      return submitIntakeJson(payload);
    },
    onSuccess: (data) => {
      if (data) setAgentResponse(data);
    },
    onError: (err) => {
      Alert.alert(
        "Request Failed",
        err instanceof Error ? err.message : "Could not reach Agent 1 backend"
      );
    },
  });

  const clarifyMutation = useMutation({
    mutationFn: async (
      partial: Omit<ClarifyRequestPayload, "session_id" | "client_request_id">
    ) => {
      return submitClarification({
        session_id: sessionId,
        client_request_id: makeId("clar"),
        ...partial,
      });
    },
    onSuccess: (data) => {
      setAgentResponse(data);
    },
    onError: (err) => {
      Alert.alert(
        "Clarification Failed",
        err instanceof Error ? err.message : "Could not submit clarification"
      );
    },
  });

  const handleReset = () => {
    setSessionId(makeId("sess"));
    setAgentResponse(null);
  };

  return (
    <SafeAreaView style={styles.safe}>
      <StatusBar style="dark" />
      <View style={styles.header}>
        <Text style={styles.headerTitle}>GraminLogix</Text>
        <Text style={styles.headerSub}>Agent 1: Shipment Understanding</Text>
      </View>

      <View style={styles.body}>
        <OfflineBanner
          isConnected={isConnected}
          queuedCount={queuedCount}
          onSyncNow={handleSyncNow}
        />

        {agentResponse?.status === "validated" ? (
          <ShipmentConfirmedScreen
            agentResponse={agentResponse}
            onNewShipment={handleReset}
          />
        ) : agentResponse?.status === "needs_clarification" ? (
          <ClarificationScreen
            agentResponse={agentResponse}
            isSubmitting={clarifyMutation.isPending}
            onSubmitClarify={(p) => clarifyMutation.mutate(p)}
            onReset={handleReset}
          />
        ) : (
          <IntakeScreen
            businessId={businessId}
            language={language}
            onChangeLanguage={setLanguage}
            gps={gps}
            isAtPickup={isAtPickup}
            onToggleAtPickup={toggleIsAtPickup}
            onRefreshGps={() => captureLocation()}
            isRecording={isRecording}
            onStartRecording={startRecording}
            onStopRecording={stopRecording}
            isSubmitting={intakeMutation.isPending}
            onSubmitIntake={(args) => intakeMutation.mutate(args)}
            prefillForm={
              agentResponse?.status === "fallback_to_form"
                ? agentResponse.estimated_fields
                : undefined
            }
          />
        )}
      </View>
    </SafeAreaView>
  );
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <Agent1AppShell />
    </QueryClientProvider>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: "#F3F4F6" },
  header: {
    backgroundColor: "#0F766E",
    paddingHorizontal: 16,
    paddingVertical: 14,
  },
  headerTitle: { color: "#FFFFFF", fontSize: 19, fontWeight: "800" },
  headerSub: { color: "#CCFBF1", fontSize: 12, marginTop: 2 },
  body: { flex: 1, padding: 14 },
});
