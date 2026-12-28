"use client";
// Pilot, the assistant, in a side panel on every signed-in screen: the point is not
// having to leave what you are doing to ask. It reads your data and never
// changes it. The server enforces that (backend services/chat_tools.py);
// this panel shows what it said, and under each answer what it looked at.
//
// Open or closed lives in this module, so it survives moving between pages
// (each page mounts its own AppShell, but client navigation keeps modules).
// The open conversation's id lives in localStorage, so it survives a reload.
import {
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import {
  ApiError,
  deleteChatConversation,
  getChatConversation,
  getChatConversations,
  getProfile,
  sendChat,
} from "@/lib/api";
import { shortDate } from "@/lib/format";
import type { ChatConversation, ChatMessage, ChatTool } from "@/lib/types";
import { XIcon } from "./icons";
import { Button, ErrorNote } from "./ui";

const CONVERSATION_KEY = "step1.chat.conversation";
const MESSAGE_MAX = 4000;

// ---------- open or closed, shared by every AppShell ----------

let isOpen = false;
const listeners = new Set<() => void>();

export function setChatOpen(open: boolean) {
  isOpen = open;
  listeners.forEach((l) => l());
}

export function useChatOpen(): boolean {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => {
        listeners.delete(l);
      };
    },
    () => isOpen,
    () => false
  );
}

// ---------- the open conversation, across reloads ----------

function storedConversation(): number | null {
  try {
    const id = Number(window.localStorage.getItem(CONVERSATION_KEY));
    return Number.isInteger(id) && id > 0 ? id : null;
  } catch {
    return null;
  }
}

function storeConversation(id: number | null) {
  try {
    if (id === null) window.localStorage.removeItem(CONVERSATION_KEY);
    else window.localStorage.setItem(CONVERSATION_KEY, String(id));
  } catch {
    // The panel still works; it just forgets the conversation on reload.
  }
}

// ---------- what an answer was built from ----------

const LOOKED: Record<ChatTool, string> = {
  get_profile: "your profile",
  list_applications: "your applications",
  get_application: "an application's timeline",
  list_saved: "your saved postings",
  search_feed: "your matches",
  get_board_stats: "the board",
  list_top_employers: "the largest employers",
};

export function lookedAt(tools: ChatTool[]): string | null {
  const parts = tools.map((t) => LOOKED[t] ?? t.replace(/_/g, " "));
  if (!parts.length) return null;
  const list = parts.length === 1 ? parts[0] : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
  return `Checked ${list}.`;
}

// ---------- the panel ----------

const headerButton = "rounded-chip px-2 py-1.5 text-sm text-muted hover:text-fg";

export function ChatPanel({ onClose }: { onClose: () => void }) {
  const [view, setView] = useState<"chat" | "history">("chat");
  // Read once, when the panel opens: it only ever renders in the browser.
  const [initialId] = useState(storedConversation);
  const [loaded, setLoaded] = useState(initialId === null);
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [topField, setTopField] = useState<string | null>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    composer.current?.focus();
  }, []);

  useEffect(() => {
    if (initialId === null) return;
    let gone = false;
    getChatConversation(initialId)
      .then((c) => {
        if (gone) return;
        if (c) {
          setConversationId(c.id);
          setMessages(c.messages);
        } else {
          storeConversation(null); // deleted, or past retention
        }
      })
      .catch(() => {
        // Start fresh; asking again still works.
      })
      .finally(() => {
        if (!gone) setLoaded(true);
      });
    return () => {
      gone = true;
    };
  }, [initialId]);

  useEffect(() => {
    let gone = false;
    getProfile()
      .then((p) => {
        if (!gone) setTopField(p?.interests?.[0]?.label ?? null);
      })
      .catch(() => {});
    return () => {
      gone = true;
    };
  }, []);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [messages, busy]);

  /** Let go of the open conversation, staying on whichever view is showing. */
  function forget() {
    setConversationId(null);
    setMessages([]);
    storeConversation(null);
    setError(null);
  }

  function startOver() {
    forget();
    setView("chat");
    composer.current?.focus();
  }

  async function open(id: number) {
    setError(null);
    try {
      const c = await getChatConversation(id);
      if (!c) return startOver();
      setConversationId(c.id);
      setMessages(c.messages);
      storeConversation(c.id);
      setView("chat");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't open that conversation.");
    }
  }

  async function send(text: string) {
    const message = text.trim();
    if (!message || busy) return;
    setError(null);
    setBusy(true);
    const mine: ChatMessage = {
      role: "user",
      content: message,
      created_at: new Date().toISOString(),
      looked_at: [],
    };
    setMessages((m) => [...m, mine]);
    setDraft("");
    try {
      const r = await sendChat(message, conversationId ?? undefined);
      setConversationId(r.conversation_id);
      storeConversation(r.conversation_id);
      setMessages((m) => [...m, r.message]);
    } catch (e) {
      // Nothing was stored: take the message back so it can be sent again.
      setMessages((m) => m.filter((x) => x !== mine));
      setDraft(message);
      if (e instanceof ApiError && e.status === 404) {
        setConversationId(null);
        setMessages([]);
        storeConversation(null);
        setError("That conversation is gone. Send again to start a new one.");
      } else {
        setError(e instanceof Error ? e.message : "Couldn't reach Pilot.");
      }
    } finally {
      setBusy(false);
      composer.current?.focus();
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    void send(draft);
  }

  function onComposerKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void send(draft);
    }
  }

  const starters = [
    "Which applications have gone quiet?",
    "What should I follow up on this week?",
    topField ? `Any new ${topField} roles for me?` : "Any new roles matching my top field?",
  ];

  return (
    <aside
      aria-labelledby="chat-heading"
      data-testid="chat-panel"
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose();
      }}
      className="fixed inset-y-0 right-0 z-30 flex w-full flex-col pb-[env(safe-area-inset-bottom)] pr-[env(safe-area-inset-right)] pt-[env(safe-area-inset-top)] border-l border-line bg-surface text-fg sm:w-[400px]"
    >
      <div className="flex h-12 shrink-0 items-center gap-1 border-b border-line px-3 sm:h-14">
        <h2 id="chat-heading" className="mr-auto text-base font-semibold">
          {view === "history" ? "Past conversations" : "Pilot"}
        </h2>
        {view === "chat" ? (
          <button type="button" onClick={() => setView("history")} className={headerButton}>
            History
          </button>
        ) : (
          <button type="button" onClick={() => setView("chat")} className={headerButton}>
            Back
          </button>
        )}
        <button type="button" onClick={startOver} className={headerButton} data-testid="chat-new">
          New
        </button>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close Pilot"
          className="inline-flex h-9 w-9 items-center justify-center rounded-control text-muted hover:bg-surface-2 hover:text-fg"
        >
          <XIcon />
        </button>
      </div>

      {view === "history" ? (
        <History current={conversationId} onOpen={open} onDeleted={(id) => id === conversationId && forget()} />
      ) : (
        <>
          <div
            role="log"
            aria-live="polite"
            aria-label="Conversation"
            className="flex-1 space-y-4 overflow-y-auto overscroll-contain px-4 py-4"
          >
            {!loaded ? null : messages.length === 0 ? (
              <div data-testid="chat-empty">
                {/* Pilot's greeting, set like its answers. Shown, never sent or stored. */}
                <p className="text-sm leading-relaxed">
                  Welcome. My name is Pilot. Ask me anything about StEP1.
                </p>
                <p className="mt-1 text-sm text-muted">
                  Pilot can see your applications, your matches and your profile. It looks things up and
                  tells you what it found. It can&apos;t change anything.
                </p>
                <ul className="mt-3 space-y-2">
                  {starters.map((s) => (
                    <li key={s}>
                      <button
                        type="button"
                        onClick={() => void send(s)}
                        disabled={busy}
                        className="w-full rounded-control border border-line px-3 py-2 text-left text-sm hover:bg-surface-2"
                      >
                        {s}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              messages.map((m, i) =>
                m.role === "user" ? (
                  <p
                    key={i}
                    data-testid="chat-user"
                    className="ml-auto w-fit max-w-[85%] whitespace-pre-wrap rounded-card bg-accent-soft px-3 py-2 text-sm"
                  >
                    {m.content}
                  </p>
                ) : (
                  <div key={i} data-testid="chat-reply">
                    <p className="whitespace-pre-wrap text-sm leading-relaxed">{m.content}</p>
                    {lookedAt(m.looked_at) && (
                      <p className="mt-1 text-xs text-muted" data-testid="chat-looked-at">
                        {lookedAt(m.looked_at)}
                      </p>
                    )}
                  </div>
                )
              )
            )}
            {busy && (
              <p role="status" className="text-sm text-muted">
                Looking into it…
              </p>
            )}
            <div ref={end} />
          </div>

          <form onSubmit={onSubmit} className="shrink-0 border-t border-line p-3">
            {error && (
              <div className="mb-2">
                <ErrorNote>{error}</ErrorNote>
              </div>
            )}
            <label htmlFor="chat-message" className="sr-only">
              Message Pilot
            </label>
            <textarea
              id="chat-message"
              ref={composer}
              rows={2}
              maxLength={MESSAGE_MAX}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={onComposerKey}
              placeholder="Ask Pilot about your search"
              className="w-full resize-none rounded-control border border-line-strong bg-surface px-3 py-2 text-[15px] text-fg placeholder:text-faint"
            />
            <div className="mt-2 flex items-center justify-between gap-2">
              <span className="text-xs text-muted">Enter to send, Shift+Enter for a new line</span>
              <Button type="submit" variant="primary" size="sm" busy={busy} disabled={!draft.trim()}>
                Send
              </Button>
            </div>
          </form>
        </>
      )}
    </aside>
  );
}

function History({
  current,
  onOpen,
  onDeleted,
}: {
  current: number | null;
  onOpen: (id: number) => void;
  onDeleted: (id: number) => void;
}) {
  const [items, setItems] = useState<ChatConversation[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let gone = false;
    getChatConversations()
      .then((i) => {
        if (!gone) setItems(i);
      })
      .catch((e) => {
        if (!gone) setError(e instanceof Error ? e.message : "Couldn't load your conversations.");
      });
    return () => {
      gone = true;
    };
  }, []);

  async function remove(id: number) {
    setError(null);
    try {
      await deleteChatConversation(id);
      setItems((xs) => xs?.filter((x) => x.id !== id) ?? null);
      onDeleted(id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't delete that conversation.");
    }
  }

  return (
    <div className="flex-1 overflow-y-auto overscroll-contain px-4 py-4" data-testid="chat-history">
      {error && <ErrorNote>{error}</ErrorNote>}
      {items?.length === 0 && <p className="text-sm text-muted">No conversations yet.</p>}
      {items && items.length > 0 && (
        <ul className="divide-y divide-line">
          {items.map((c) => (
            <li key={c.id} className="flex items-center gap-2 py-2">
              <button
                type="button"
                onClick={() => onOpen(c.id)}
                aria-current={c.id === current ? "true" : undefined}
                className="min-w-0 flex-1 text-left"
              >
                <span className="block truncate text-sm font-medium">{c.title}</span>
                <span className="block text-xs text-muted">{shortDate(c.last_message_at)}</span>
              </button>
              <button
                type="button"
                onClick={() => void remove(c.id)}
                aria-label={`Delete "${c.title}"`}
                className="shrink-0 rounded-chip px-2 py-1.5 text-sm text-muted hover:text-danger"
              >
                Delete
              </button>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-4 text-xs text-muted">
        A conversation is deleted 90 days after its last message, or as soon as you delete it here.
      </p>
    </div>
  );
}
