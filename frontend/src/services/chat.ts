import { request } from "@/services/api";
import type { ChatMessage, ChatSession, ChatSessionDetail } from "@/types/chat";

const enc = encodeURIComponent;

export const listChatSessions = () => request<ChatSession[]>("/api/chat/sessions");
export const createChatSession = (body: { project_id?: string | null; title?: string }) =>
  request<ChatSession>("/api/chat/sessions", { method: "POST", json: body });
export const getChatSession = (id: string) => request<ChatSessionDetail>(`/api/chat/sessions/${enc(id)}`);
export const updateChatSession = (id: string, body: { title?: string; project_id?: string | null }) =>
  request<ChatSession>(`/api/chat/sessions/${enc(id)}`, { method: "PATCH", json: body });
export const deleteChatSession = (id: string) => request<void>(`/api/chat/sessions/${enc(id)}`, { method: "DELETE" });
export const askQuestion = (id: string, content: string) =>
  request<{ question: ChatMessage; answer: ChatMessage }>(`/api/chat/sessions/${enc(id)}/messages`, { method: "POST", json: { content } });
/** PHASE 2: stop my answer (waiting → never starts; writing → the model call is closed) / make a failed or stopped one again */
export const cancelAnswer = (messageId: string) => request<ChatMessage>(`/api/chat/messages/${enc(messageId)}/cancel`, { method: "POST" });
export const retryAnswer = (messageId: string) => request<ChatMessage>(`/api/chat/messages/${enc(messageId)}/retry`, { method: "POST" });
