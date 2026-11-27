import React from "react";
import { StyleSheet, Text, TouchableOpacity, View } from "react-native";

interface OfflineBannerProps {
  isConnected: boolean;
  queuedCount: number;
  onSyncNow: () => void;
}

export function OfflineBanner({
  isConnected,
  queuedCount,
  onSyncNow,
}: OfflineBannerProps) {
  if (isConnected && queuedCount === 0) {
    return null;
  }

  return (
    <View
      style={[
        styles.banner,
        isConnected ? styles.syncBanner : styles.offlineBanner,
      ]}
    >
      <View style={styles.textWrap}>
        <Text style={styles.title}>
          {!isConnected
            ? "Offline Mode"
            : `${queuedCount} Draft(s) Ready to Sync`}
        </Text>
        <Text style={styles.subtitle}>
          {!isConnected
            ? `Drafts & voice notes are saved locally (${queuedCount} queued).`
            : "Internet restored. Syncing queued shipment drafts."}
        </Text>
      </View>
      {isConnected && queuedCount > 0 && (
        <TouchableOpacity style={styles.syncButton} onPress={onSyncNow}>
          <Text style={styles.syncButtonText}>Sync</Text>
        </TouchableOpacity>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  banner: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: 14,
    paddingVertical: 10,
    borderRadius: 10,
    marginBottom: 12,
  },
  offlineBanner: {
    backgroundColor: "#FEF3C7",
    borderColor: "#F59E0B",
    borderWidth: 1,
  },
  syncBanner: {
    backgroundColor: "#DBEAFE",
    borderColor: "#3B82F6",
    borderWidth: 1,
  },
  textWrap: {
    flex: 1,
    paddingRight: 8,
  },
  title: {
    fontSize: 13,
    fontWeight: "700",
    color: "#111827",
  },
  subtitle: {
    fontSize: 12,
    color: "#374151",
    marginTop: 2,
  },
  syncButton: {
    backgroundColor: "#2563EB",
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: 6,
  },
  syncButtonText: {
    color: "#FFFFFF",
    fontSize: 12,
    fontWeight: "700",
  },
});
