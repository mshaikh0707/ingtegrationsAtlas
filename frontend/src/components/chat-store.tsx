import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, postJson } from "@/api/client";
import type { AskResponse } from "@/api/types";

/** One question and what came back. `askedAt` is when it was sent, for the elapsed time. */
export type Turn = {
  id: string;
  question: string;
  askedAt: number;
  answer?: AskResponse;
  error?: { message: string; runId: string | null };
};

const SESSION_KEY = "atlas.session";
const TURNS_KEY = "atlas.turns";
export const MAX_QUESTION = 1000;

function newSession(): string {
  const id = crypto.randomUUID();
  localStorage.setItem(SESSION_KEY, id);
  return id;
}

function savedTurns(): Turn[] {
  try {
    const turns = JSON.parse(sessionStorage.getItem(TURNS_KEY) ?? "[]") as Partial<Turn>[];
    // Only a reload gets here with a question still open, and its request died with the page.
    const interrupted = { message: "This question was interrupted when the page reloaded. Ask it again.", runId: null };
    return turns.map((t) => ({
      id: t.id ?? crypto.randomUUID(),
      question: t.question ?? "",
      askedAt: t.askedAt ?? 0,
      ...(t.answer || t.error ? { answer: t.answer, error: t.error } : { error: interrupted }),
    }));
  } catch {
    return [];
  }
}

type ChatState = {
  turns: Turn[];
  pending: boolean;
  /** An answer arrived while the chat was not on screen. */
  unseen: boolean;
  draft: string;
  setDraft: (text: string) => void;
  ask: (question: string) => void;
  restart: () => void;
  /** The chat page says it is on screen (true) or not (false). */
  setVisible: (visible: boolean) => void;
};

const Chat = createContext<ChatState | null>(null);

export function useChat(): ChatState {
  const chat = useContext(Chat);
  if (!chat) throw new Error("useChat needs a ChatProvider");
  return chat;
}

/**
 * Holds the conversation above the routes, so a question keeps going and its answer
 * lands while another page is open.
 */
export function ChatProvider({ children }: { children: ReactNode }) {
  const [turns, setTurns] = useState<Turn[]>(savedTurns);
  const [draft, setDraft] = useState("");
  const [unseen, setUnseen] = useState(false);
  const session = useRef(localStorage.getItem(SESSION_KEY) ?? newSession());
  const visible = useRef(false);

  useEffect(() => {
    sessionStorage.setItem(TURNS_KEY, JSON.stringify(turns));
  }, [turns]);

  const pending = turns.some((t) => !t.answer && !t.error);

  const settle = useCallback((id: string, patch: Pick<Turn, "answer" | "error">) => {
    setTurns((all) => all.map((t) => (t.id === id ? { ...t, ...patch } : t)));
    if (!visible.current) setUnseen(true);
  }, []);

  const ask = useCallback(
    (question: string) => {
      const text = question.trim().slice(0, MAX_QUESTION);
      if (!text || pending) return;
      const id = crypto.randomUUID();
      const sessionId = session.current;
      setTurns((all) => [...all, { id, question: text, askedAt: Date.now() }]);
      setDraft("");
      postJson<AskResponse>("/ask", { question: text, session_id: sessionId }).then(
        (answer) => {
          // A new chat started meanwhile: this answer belongs to the old one.
          if (session.current === sessionId) settle(id, { answer });
        },
        (e: unknown) => {
          if (session.current !== sessionId) return;
          const message = e instanceof Error ? e.message : "The question failed.";
          settle(id, { error: { message, runId: e instanceof ApiError ? e.runId : null } });
        },
      );
    },
    [pending, settle],
  );

  const restart = useCallback(() => {
    session.current = newSession();
    setTurns([]);
    setUnseen(false);
  }, []);

  const setVisible = useCallback((on: boolean) => {
    visible.current = on;
    if (on) setUnseen(false);
  }, []);

  const value = useMemo(
    () => ({ turns, pending, unseen, draft, setDraft, ask, restart, setVisible }),
    [turns, pending, unseen, draft, ask, restart, setVisible],
  );
  return <Chat.Provider value={value}>{children}</Chat.Provider>;
}
