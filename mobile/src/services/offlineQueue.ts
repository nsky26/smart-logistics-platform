import AsyncStorage from "@react-native-async-storage/async-storage";
import { AgentResponse, OfflineDraft } from "../types/shipment";
import { submitIntakeJson, submitIntakeVoice } from "./api";

const QUEUE_KEY = "graminlogix_offline_draft_queue_v1";

export async function getOfflineDrafts(): Promise<OfflineDraft[]> {
  try {
    const raw = await AsyncStorage.getItem(QUEUE_KEY);
    return raw ? (JSON.parse(raw) as OfflineDraft[]) : [];
  } catch {
    return [];
  }
}

export async function enqueueOfflineDraft(draft: OfflineDraft): Promise<OfflineDraft[]> {
  const existing = await getOfflineDrafts();
  const updated = [...existing, draft];
  await AsyncStorage.setItem(QUEUE_KEY, JSON.stringify(updated));
  return updated;
}

export async function removeOfflineDraft(draftId: string): Promise<OfflineDraft[]> {
  const existing = await getOfflineDrafts();
  const updated = existing.filter((d) => d.id !== draftId);
  await AsyncStorage.setItem(QUEUE_KEY, JSON.stringify(updated));
  return updated;
}

export async function syncOfflineDrafts(): Promise<{
  syncedCount: number;
  responses: AgentResponse[];
}> {
  const drafts = await getOfflineDrafts();
  if (drafts.length === 0) {
    return { syncedCount: 0, responses: [] };
  }

  const responses: AgentResponse[] = [];
  let syncedCount = 0;

  for (const draft of drafts) {
    try {
      const resp = draft.audio_uri
        ? await submitIntakeVoice(draft.payload, draft.audio_uri)
        : await submitIntakeJson(draft.payload);
      responses.push(resp);
      await removeOfflineDraft(draft.id);
      syncedCount += 1;
    } catch {
      // Stop on first network failure; retry next time connectivity returns
      break;
    }
  }

  return { syncedCount, responses };
}
