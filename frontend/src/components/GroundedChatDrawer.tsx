"use client";

import { useEffect, useRef, useState } from "react";
import { api, DashboardData, formatINR } from "@/lib/api";

type LangMode = "auto" | "hi" | "en";
type VoiceGender = "female" | "male";

interface Msg {
  id?: string;
  role: "user" | "assistant";
  text: string;
  audioUrl?: string;
  replyAudioUrl?: string;
  detectedLanguage?: string;
  isVoice?: boolean;
  citations?: string[];
  guardrail_status?: string;
  createdAt?: string;
}

interface SessionItem {
  id: string;
  title: string;
  purpose: string;
  message_count: number;
  preview: string;
  created_at: string;
  updated_at: string;
}

function renderInlineBold(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={i} className="font-semibold text-white">
          {part.slice(2, -2)}
        </strong>
      );
    }
    return <span key={i}>{part}</span>;
  });
}

function FormattedMessage({ text, isUser }: { text: string; isUser: boolean }) {
  if (isUser) {
    return <p className="whitespace-pre-wrap">{text}</p>;
  }
  const lines = text.split(/\r?\n/);
  return (
    <div className="space-y-1.5">
      {lines.map((rawLine, idx) => {
        const line = rawLine.trim();
        if (!line) return <div key={idx} className="h-1" />;
        if (line.startsWith("### ") || line.startsWith("## ")) {
          const title = line.replace(/^#{2,3}\s+/, "");
          return (
            <h4
              key={idx}
              className="border-b border-white/10 pb-1 pt-1 text-[12px] font-bold tracking-tight text-white"
            >
              {renderInlineBold(title)}
            </h4>
          );
        }
        if (/^[-*•]\s+/.test(line)) {
          const body = line.replace(/^[-*•]\s+/, "");
          return (
            <div key={idx} className="flex items-start gap-2 pl-1">
              <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-sky-300" />
              <p className="flex-1 text-zinc-200">{renderInlineBold(body)}</p>
            </div>
          );
        }
        const numMatch = line.match(/^(\d+)\.\s+(.*)$/);
        if (numMatch) {
          return (
            <div key={idx} className="flex items-start gap-2 pl-1">
              <span className="min-w-[14px] font-bold text-zinc-300">{numMatch[1]}.</span>
              <p className="flex-1 text-zinc-200">{renderInlineBold(numMatch[2])}</p>
            </div>
          );
        }
        return (
          <p key={idx} className="text-zinc-200">
            {renderInlineBold(line)}
          </p>
        );
      })}
    </div>
  );
}

function formatMsgTime(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

interface SpeechRecognitionAlternativeLike {
  transcript: string;
}

interface SpeechRecognitionResultLike {
  0: SpeechRecognitionAlternativeLike;
}

interface SpeechRecognitionEventLike {
  results: ArrayLike<SpeechRecognitionResultLike>;
}

interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: (() => void) | null;
  start: () => void;
  stop: () => void;
}

const STARTERS_EN = [
  "Show my 56-day cash range",
  "What is the name of this company and how can we grow in 5 years?",
  "Which overdue customer should I follow up with first?",
];

const STARTERS_HI = [
  "मेरी कंपनी का नाम क्या है और हम अगले 5 साल में कैसे ग्रो कर सकते हैं?",
  "क्या अगले तीन हफ्तों में कैश की कमी होगी और आज मुझे क्या करना चाहिए?",
  "कौन से ग्राहक पर सबसे ज़्यादा पैसा बकाया है?",
];

function base64ToObjectUrl(b64: string, mime = "audio/mpeg"): string {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return URL.createObjectURL(new Blob([bytes], { type: mime }));
}

export function GroundedChatDrawer({ businessId }: { businessId: string }) {
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [dashCtx, setDashCtx] = useState<DashboardData | null>(null);
  const [showWhy, setShowWhy] = useState(true);

  // Language & Neural AI Voice state
  const [langMode, setLangMode] = useState<LangMode>("auto");
  const [voiceGender, setVoiceGender] = useState<VoiceGender>("female");
  const [recording, setRecording] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [liveCaption, setLiveCaption] = useState("");
  const [voiceError, setVoiceError] = useState("");
  const [voiceReplyEnabled, setVoiceReplyEnabled] = useState(true);
  const [speakingIdx, setSpeakingIdx] = useState<number | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyLoaded, setHistoryLoaded] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [historyQuery, setHistoryQuery] = useState("");
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [sessionsLoading, setSessionsLoading] = useState(false);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [activeSessionTitle, setActiveSessionTitle] = useState<string | null>(null);
  const [activeSessionPurpose, setActiveSessionPurpose] = useState<string | null>(null);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const speechRef = useRef<SpeechRecognitionLike | null>(null);
  const liveCaptionRef = useRef<string>("");
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const audioPlayerRef = useRef<HTMLAudioElement | null>(null);
  const playbackTokenRef = useRef(0);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  function stopSpeaking() {
    playbackTokenRef.current += 1;
    if (audioPlayerRef.current) {
      audioPlayerRef.current.pause();
      audioPlayerRef.current.currentTime = 0;
      audioPlayerRef.current = null;
    }
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    setSpeakingIdx(null);
  }

  function speakFallbackBrowser(text: string, lang: string, msgIndex?: number) {
    if (typeof window === "undefined" || !("speechSynthesis" in window) || !text.trim()) return;
    window.speechSynthesis.cancel();
    const cleaned = lang === "hi" ? text.replace(/₹/g, "") : text.replace(/₹/g, "rupees ");
    const utter = new SpeechSynthesisUtterance(cleaned);
    utter.lang = lang === "hi" ? "hi-IN" : "en-IN";
    utter.rate = 1.02;
    utter.onend = () => setSpeakingIdx(null);
    utter.onerror = () => setSpeakingIdx(null);
    if (msgIndex !== undefined) setSpeakingIdx(msgIndex);
    window.speechSynthesis.speak(utter);
  }

  async function playAssistantVoice(text: string, msgIndex: number, cachedUrl?: string, detectedLang = "en") {
    stopSpeaking();
    const myToken = playbackTokenRef.current;
    try {
      let playUrl = cachedUrl;
      if (!playUrl) {
        const blob = await api.speakChat(businessId, text, {
          language: langMode === "auto" ? (detectedLang === "hi" ? "hi" : "en") : langMode,
          voice_gender: voiceGender,
        });
        if (myToken !== playbackTokenRef.current) return;
        playUrl = URL.createObjectURL(blob);
        setMessages((prev) =>
          prev.map((m, i) => (i === msgIndex ? { ...m, replyAudioUrl: playUrl } : m))
        );
      }
      if (myToken !== playbackTokenRef.current) return;
      const audio = new Audio(playUrl);
      audioPlayerRef.current = audio;
      setSpeakingIdx(msgIndex);
      audio.onended = () => {
        if (audioPlayerRef.current === audio) {
          audioPlayerRef.current = null;
          setSpeakingIdx(null);
        }
      };
      audio.onerror = () => {
        if (audioPlayerRef.current === audio) {
          audioPlayerRef.current = null;
          speakFallbackBrowser(text, detectedLang, msgIndex);
        }
      };
      await audio.play();
    } catch {
      if (myToken === playbackTokenRef.current) {
        speakFallbackBrowser(text, detectedLang, msgIndex);
      }
    }
  }

  async function refreshSessions(q?: string) {
    if (!businessId) return;
    setSessionsLoading(true);
    try {
      const res = await api.listChatSessions(businessId, q);
      setSessions(res.sessions);
      return res.sessions;
    } catch {
      return [];
    } finally {
      setSessionsLoading(false);
    }
  }

  async function loadSessionMessages(session: SessionItem) {
    setHistoryLoading(true);
    stopSpeaking();
    try {
      const res = await api.getChatHistory(businessId, 100, session.id);
      setMessages(
        res.messages.map((m) => ({
          id: m.id,
          role: m.role,
          text: m.content,
          citations: m.citations,
          guardrail_status: m.role === "assistant" ? m.guardrail_status : undefined,
          detectedLanguage: m.detected_language,
          createdAt: m.created_at,
        }))
      );
      setActiveSessionId(session.id);
      setActiveSessionTitle(session.title);
      setActiveSessionPurpose(session.purpose);
      setShowHistory(false);
    } finally {
      setHistoryLoading(false);
    }
  }

  useEffect(() => {
    setHistoryLoaded(false);
    setMessages([]);
    setSessions([]);
    setActiveSessionId(null);
    setActiveSessionTitle(null);
    setActiveSessionPurpose(null);
    setShowHistory(false);
    setDashCtx(null);
  }, [businessId]);

  useEffect(() => {
    if (!open || !businessId) return;
    if (!dashCtx) {
      api.getDashboard(businessId).then(setDashCtx).catch(() => {});
    }
    if (historyLoaded) return;
    let active = true;
    setHistoryLoading(true);
    api
      .listChatSessions(businessId)
      .then(async (sRes) => {
        if (!active) return;
        setSessions(sRes.sessions);
        if (sRes.sessions.length > 0) {
          const latest = sRes.sessions[0];
          const hRes = await api.getChatHistory(businessId, 100, latest.id);
          if (!active) return;
          setActiveSessionId(latest.id);
          setActiveSessionTitle(latest.title);
          setActiveSessionPurpose(latest.purpose);
          setMessages(
            hRes.messages.map((m) => ({
              id: m.id,
              role: m.role,
              text: m.content,
              citations: m.citations,
              guardrail_status: m.role === "assistant" ? m.guardrail_status : undefined,
              detectedLanguage: m.detected_language,
              createdAt: m.created_at,
            }))
          );
        }
        setHistoryLoaded(true);
      })
      .catch(() => {
        if (active) setHistoryLoaded(true);
      })
      .finally(() => {
        if (active) setHistoryLoading(false);
      });
    return () => {
      active = false;
    };
  }, [open, historyLoaded, businessId, dashCtx]);

  useEffect(() => {
    if (!showHistory || !open || !businessId) return;
    const handle = setTimeout(() => {
      void refreshSessions(historyQuery);
    }, 200);
    return () => clearTimeout(handle);
  }, [historyQuery, showHistory, open, businessId]);

  useEffect(() => {
    if (open && !showHistory) {
      messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, open, showHistory]);

  function handleStartNewChat() {
    if (loading || recording) return;
    stopSpeaking();
    setActiveSessionId(null);
    setActiveSessionTitle(null);
    setActiveSessionPurpose(null);
    setMessages([]);
    setShowHistory(false);
  }

  async function handleDeleteSession(sessionId: string) {
    try {
      await api.deleteChatSession(businessId, sessionId);
      setSessions((prev) => prev.filter((s) => s.id !== sessionId));
      if (activeSessionId === sessionId) {
        setActiveSessionId(null);
        setActiveSessionTitle(null);
        setActiveSessionPurpose(null);
        setMessages([]);
      }
    } catch {
      // ignore transient error
    }
  }

  useEffect(() => {
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
      if (audioPlayerRef.current) {
        audioPlayerRef.current.pause();
        audioPlayerRef.current = null;
      }
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
      if (speechRef.current) {
        try {
          speechRef.current.stop();
        } catch {
          // ignore cleanup errors
        }
      }
    };
  }, []);

  async function send(query: string) {
    if (!query.trim() || loading) return;
    setVoiceError("");
    setShowHistory(false);
    stopSpeaking();
    setMessages((prev) => [
      ...prev,
      { role: "user", text: query, createdAt: new Date().toISOString() },
    ]);
    setInput("");
    setLoading(true);
    try {
      const res = await api.chat(businessId, query, {
        language: langMode,
        voice_gender: voiceGender,
        include_audio: false,
        session_id: activeSessionId,
      });
      if (res.session_id) {
        setActiveSessionId(res.session_id);
        setActiveSessionTitle(res.session_title ?? null);
        setActiveSessionPurpose(res.session_purpose ?? null);
        void refreshSessions(historyQuery);
      }
      const replyAudioUrl = res.audio_base64
        ? base64ToObjectUrl(res.audio_base64, res.audio_mime || "audio/mpeg")
        : undefined;

      const targetIdx = messages.length + 1;
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          text: res.answer,
          citations: res.citations,
          guardrail_status: res.guardrail_status,
          detectedLanguage: res.detected_language,
          replyAudioUrl,
          createdAt: new Date().toISOString(),
        },
      ]);
      if (voiceReplyEnabled) {
        void playAssistantVoice(res.answer, targetIdx, replyAudioUrl, res.detected_language);
      }
    } catch (e: unknown) {
      setMessages((prev) => [
        ...prev,
        { role: "assistant", text: e instanceof Error ? e.message : "Failed to reach chat service." },
      ]);
    } finally {
      setLoading(false);
    }
  }

  async function sendVoiceBlob(blob: Blob, captionHint?: string) {
    const audioUrl = URL.createObjectURL(blob);
    setShowHistory(false);
    setMessages((prev) => [
      ...prev,
      {
        role: "user",
        text: langMode === "hi" ? "आवाज़ समझी जा रही है..." : "Transcribing speech (Hindi / English)...",
        audioUrl,
        isVoice: true,
        createdAt: new Date().toISOString(),
      },
    ]);
    setLoading(true);
    try {
      const res = await api.chatVoice(businessId, blob, captionHint, {
        language: langMode,
        voice_gender: voiceGender,
        include_audio: false,
        session_id: activeSessionId,
      });
      if (res.session_id) {
        setActiveSessionId(res.session_id);
        setActiveSessionTitle(res.session_title ?? null);
        setActiveSessionPurpose(res.session_purpose ?? null);
        void refreshSessions(historyQuery);
      }
      const replyAudioUrl = res.audio_base64
        ? base64ToObjectUrl(res.audio_base64, res.audio_mime || "audio/mpeg")
        : undefined;

      const targetIdx = messages.length + 1;
      setMessages((prev) => {
        const updated = [...prev];
        for (let i = updated.length - 1; i >= 0; i -= 1) {
          if (updated[i].role === "user" && updated[i].isVoice) {
            updated[i] = {
              ...updated[i],
              text: res.transcript || "Voice note (no clear speech detected)",
              createdAt: updated[i].createdAt || new Date().toISOString(),
            };
            break;
          }
        }
        return [
          ...updated,
          {
            role: "assistant",
            text: res.answer,
            citations: res.citations,
            guardrail_status: res.guardrail_status,
            detectedLanguage: res.detected_language,
            replyAudioUrl,
            createdAt: new Date().toISOString(),
          },
        ];
      });
      if (voiceReplyEnabled) {
        void playAssistantVoice(res.answer, targetIdx, replyAudioUrl, res.detected_language);
      }
    } catch (e: unknown) {
      setMessages((prev) => [
        ...prev,
        { role: "assistant", text: e instanceof Error ? e.message : "Failed to process voice note." },
      ]);
    } finally {
      setLoading(false);
    }
  }

  async function startVoiceNote() {
    if (recording || loading) return;
    stopSpeaking();
    setVoiceError("");
    setLiveCaption("");
    liveCaptionRef.current = "";

    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      setVoiceError("Microphone recording is unavailable in this browser context (requires HTTPS or localhost).");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      chunksRef.current = [];

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) {
          chunksRef.current.push(ev.data);
        }
      };

      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        if (timerRef.current) {
          clearInterval(timerRef.current);
          timerRef.current = null;
        }
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
        const capturedCaption = liveCaptionRef.current.trim();
        setRecording(false);
        setElapsedSec(0);
        setLiveCaption("");
        liveCaptionRef.current = "";
        if (blob.size > 0) {
          void sendVoiceBlob(blob, capturedCaption || undefined);
        }
      };

      const win = window as unknown as {
        SpeechRecognition?: new () => SpeechRecognitionLike;
        webkitSpeechRecognition?: new () => SpeechRecognitionLike;
      };
      const SpeechCtor = win.SpeechRecognition || win.webkitSpeechRecognition;
      if (SpeechCtor) {
        try {
          const recog = new SpeechCtor();
          recog.lang = langMode === "hi" ? "hi-IN" : "en-IN";
          recog.interimResults = true;
          recog.continuous = true;
          recog.onresult = (event) => {
            const parts: string[] = [];
            for (let i = 0; i < event.results.length; i += 1) {
              parts.push(event.results[i][0].transcript);
            }
            const joined = parts.join(" ").trim();
            liveCaptionRef.current = joined;
            setLiveCaption(joined);
          };
          recog.onerror = () => {};
          recog.start();
          speechRef.current = recog;
        } catch {
          speechRef.current = null;
        }
      }

      mediaRecorderRef.current = recorder;
      recorder.start();
      setRecording(true);
      setElapsedSec(0);
      timerRef.current = setInterval(() => {
        setElapsedSec((s) => s + 1);
      }, 1000);
    } catch (err: unknown) {
      setVoiceError(
        err instanceof Error ? `Microphone access denied: ${err.message}` : "Microphone access denied."
      );
    }
  }

  function stopVoiceNote() {
    if (speechRef.current) {
      try {
        speechRef.current.stop();
      } catch {
        // ignore
      }
      speechRef.current = null;
    }
    setTimeout(() => {
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
        mediaRecorderRef.current.stop();
      }
    }, 150);
  }

  const fmtTimer = (sec: number) =>
    `${String(Math.floor(sec / 60)).padStart(2, "0")}:${String(sec % 60).padStart(2, "0")}`;

  const starters = langMode === "hi" ? STARTERS_HI : STARTERS_EN;

  // Mini Business Health & 56-Day Sparkline metrics for Right Context Sidebar
  const scorePct = dashCtx ? Math.max(0, Math.min(100, Math.round(dashCtx.health_score))) : 0;
  const ringR = 32;
  const ringC = 2 * Math.PI * ringR;
  const ringOffset = ringC * (1 - scorePct / 100);
  const topAction = dashCtx?.actions?.[0];
  const miniSeries = dashCtx?.daily_series || [];
  const miniPath = (() => {
    if (!miniSeries.length) return "";
    const vals = miniSeries.map((d) => d.base_balance_inr);
    const minV = Math.min(...vals);
    const maxV = Math.max(...vals);
    const span = Math.max(1000, maxV - minV);
    return miniSeries
      .map((d, i) => {
        const x = 6 + (i / Math.max(1, miniSeries.length - 1)) * 208;
        const y = 78 - ((d.base_balance_inr - minV) / span) * 62;
        return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
  })();
  const miniAreaPath = miniPath ? `${miniPath} L214,82 L6,82 Z` : "";

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="fixed bottom-6 right-6 z-40 inline-flex items-center gap-2.5 rounded-full border border-white/25 bg-gradient-to-b from-zinc-100 to-zinc-300 px-5 py-3 text-xs font-bold uppercase tracking-wide text-zinc-950 shadow-[0_12px_36px_rgba(0,0,0,0.75)] transition hover:scale-105 hover:from-white hover:to-zinc-200"
      >
        <span className="inline-flex h-5 w-5 items-center justify-center rounded-md bg-zinc-950 text-[10px] font-black text-white">
          F
        </span>
        Ask Business Copilot
      </button>

      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-3 backdrop-blur-md sm:p-6">
          <div className="relative flex h-[90vh] w-full max-w-5xl flex-col overflow-hidden rounded-[24px] border border-white/20 bg-gradient-to-br from-[#0e1522]/95 via-[#070b12]/98 to-[#030509] shadow-[0_32px_100px_-15px_rgba(0,0,0,0.95),inset_0_1px_0_rgba(255,255,255,0.16)]">
            {/* Subtle ambient neural glow inside cockpit */}
            <div
              aria-hidden="true"
              className="pointer-events-none absolute left-1/3 top-1/2 h-80 w-80 -translate-x-1/2 -translate-y-1/2 rounded-full bg-sky-500/10 blur-[110px]"
            />

            {/* Top Header */}
            <header className="relative z-10 flex flex-wrap items-center justify-between gap-3 border-b border-white/10 px-5 py-3.5">
              <div className="flex items-center gap-3">
                <div className="metallic-squircle flex h-9 w-9 items-center justify-center rounded-xl text-sm font-black text-white">
                  F
                </div>
                <div>
                  <h3 className="text-sm font-semibold tracking-tight text-white">
                    FounderOS Business Copilot
                  </h3>
                  <p className="text-[11px] text-zinc-400">
                    Grounded Voice &amp; Chat Copilot • Verified against your ledger
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2 text-[11px]">
                <div className="inline-flex rounded-lg border border-white/10 bg-black/40 p-0.5">
                  {(
                    [
                      { id: "auto", label: "Auto" },
                      { id: "hi", label: "हिन्दी" },
                      { id: "en", label: "English" },
                    ] as const
                  ).map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setLangMode(item.id)}
                      className={`rounded-md px-2 py-1 font-medium transition ${
                        langMode === item.id ? "bg-white text-zinc-950" : "text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>

                <button
                  type="button"
                  onClick={() => setVoiceGender((g) => (g === "female" ? "male" : "female"))}
                  className="hidden rounded-lg border border-white/15 bg-white/[0.04] px-2.5 py-1 text-zinc-300 hover:border-white/30 sm:inline-flex"
                >
                  {voiceGender === "female" ? "Swara / Neerja" : "Madhur / Prabhat"}
                </button>

                <button
                  type="button"
                  onClick={() => setShowHistory((v) => !v)}
                  className={`rounded-lg border px-2.5 py-1 font-medium transition ${
                    showHistory
                      ? "border-white/40 bg-white text-zinc-950"
                      : "border-white/15 bg-white/[0.04] text-zinc-200 hover:border-white/30"
                  }`}
                >
                  History ({sessions.length})
                </button>

                <button
                  type="button"
                  onClick={handleStartNewChat}
                  disabled={loading || recording}
                  className="rounded-lg border border-white/15 bg-white/[0.04] px-2.5 py-1 text-zinc-200 hover:border-white/30 disabled:opacity-50"
                >
                  + New
                </button>

                <button
                  type="button"
                  onClick={() => {
                    stopSpeaking();
                    setOpen(false);
                  }}
                  className="rounded-lg border border-white/15 px-2.5 py-1 text-zinc-400 hover:bg-white/10 hover:text-white"
                >
                  Close
                </button>
              </div>
            </header>

            {/* Two-Pane Body: Main Conversation (Left) + Live Business Context (Right) */}
            <div className="relative z-10 grid min-h-0 flex-1 lg:grid-cols-12">
              {/* Left Main Pane */}
              <div className="flex min-h-0 flex-col border-white/10 lg:col-span-8 lg:border-r">
                {showHistory ? (
                  <div className="flex-1 space-y-3 overflow-y-auto p-5">
                    <input
                      value={historyQuery}
                      onChange={(e) => setHistoryQuery(e.target.value)}
                      placeholder="Search saved chats by topic, purpose, or plan..."
                      className="w-full rounded-xl border border-white/15 bg-white/[0.05] px-3.5 py-2.5 text-xs text-white placeholder-zinc-500 focus:border-white/40 focus:outline-none"
                    />
                    {sessionsLoading && (
                      <p className="text-xs text-zinc-400">Searching saved conversations...</p>
                    )}
                    {!sessionsLoading && sessions.length === 0 && (
                      <div className="rounded-xl border border-white/10 bg-white/[0.03] p-4 text-xs text-zinc-400">
                        No saved conversations match your search yet. Ask a question to start a new thread.
                      </div>
                    )}
                    {sessions.map((s) => (
                      <div
                        key={s.id}
                        className={`rounded-xl border p-3.5 transition ${
                          activeSessionId === s.id
                            ? "border-white/40 bg-white/[0.08]"
                            : "border-white/10 bg-white/[0.03] hover:border-white/25"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <button
                            type="button"
                            onClick={() => void loadSessionMessages(s)}
                            className="flex-1 text-left"
                          >
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="text-xs font-semibold text-white">{s.title}</span>
                              <span className="rounded bg-white/10 px-2 py-0.5 text-[10px] font-medium text-zinc-200">
                                {s.purpose}
                              </span>
                            </div>
                            {s.preview && (
                              <p className="mt-1 line-clamp-2 text-[11px] text-zinc-400">{s.preview}</p>
                            )}
                            <p className="mt-1.5 text-[10px] text-zinc-500">
                              {s.message_count} messages • {formatMsgTime(s.updated_at)}
                            </p>
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleDeleteSession(s.id)}
                            className="rounded border border-white/10 px-2 py-0.5 text-[10px] text-zinc-400 hover:border-rose-500/40 hover:text-rose-300"
                          >
                            Delete
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="flex-1 space-y-3 overflow-y-auto p-5">
                    {/* Next Action Context Card (Mockup 3 Top Banner) */}
                    {dashCtx && topAction && (
                      <div className="rounded-2xl border border-white/15 bg-white/[0.04] p-4 shadow-inner">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[11px] font-medium uppercase tracking-wider text-zinc-400">
                            Next Action
                          </span>
                          {activeSessionTitle && (
                            <span className="rounded-full border border-white/15 bg-black/40 px-2.5 py-0.5 text-[10px] text-zinc-300">
                              {activeSessionPurpose || "Active Thread"}
                            </span>
                          )}
                        </div>
                        <p className="mt-1 text-base font-semibold text-white">{topAction.action_title}</p>
                        <button
                          type="button"
                          onClick={() => setShowWhy((v) => !v)}
                          className="mt-2 inline-flex items-center gap-1 rounded-md border border-white/15 bg-black/40 px-2 py-0.5 text-[11px] text-zinc-300 hover:border-white/30"
                        >
                          Why? {showWhy ? "▾" : "▸"}
                        </button>
                        {showWhy && (
                          <ul className="mt-2.5 space-y-1 text-xs text-zinc-300">
                            <li>• Opening Cash: {formatINR(dashCtx.business.opening_balance_inr)}</li>
                            <li>
                              • Health Score: {Math.round(dashCtx.health_score)}/100 ({dashCtx.health_band_label})
                            </li>
                            <li>
                              • Projected Low: {formatINR(dashCtx.lowest_balance_inr)} on {dashCtx.lowest_balance_date}
                            </li>
                          </ul>
                        )}
                      </div>
                    )}

                    {historyLoading && messages.length === 0 && (
                      <div className="rounded-xl border border-white/10 bg-white/[0.03] px-3.5 py-2.5 text-xs text-zinc-400">
                        Loading saved conversation history...
                      </div>
                    )}

                    {!historyLoading && messages.length === 0 && (
                      <div className="space-y-2 pt-1">
                        <p className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                          Quick Prompts (Hindi / English)
                        </p>
                        <div className="flex flex-wrap gap-2">
                          {starters.map((s) => (
                            <button
                              key={s}
                              type="button"
                              onClick={() => void send(s)}
                              className="rounded-xl border border-white/15 bg-white/[0.04] px-3.5 py-2 text-left text-xs text-zinc-200 transition hover:border-white/35 hover:bg-white/[0.09]"
                            >
                              {s}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    {messages.map((m, idx) => (
                      <div
                        key={idx}
                        className={`rounded-2xl p-3.5 text-xs leading-relaxed ${
                          m.role === "user"
                            ? "ml-10 border border-white/20 bg-white/[0.12] font-medium text-white"
                            : "mr-4 border border-white/15 bg-white/[0.04] text-zinc-200"
                        }`}
                      >
                        {m.isVoice && (
                          <div className="mb-1.5 inline-flex items-center gap-1.5 rounded bg-sky-500/15 px-2 py-0.5 text-[10px] font-bold uppercase text-sky-300">
                            <span className="h-1.5 w-1.5 rounded-full bg-sky-400" />
                            Voice Note
                          </div>
                        )}
                        <FormattedMessage text={m.text} isUser={m.role === "user"} />
                        {m.createdAt && (
                          <p className="mt-1.5 text-[10px] text-zinc-500">{formatMsgTime(m.createdAt)}</p>
                        )}
                        {m.audioUrl && <audio controls src={m.audioUrl} className="mt-2 h-8 w-full" />}
                        {m.guardrail_status && (
                          <div className="mt-2.5 flex flex-wrap items-center gap-1.5 border-t border-white/10 pt-2">
                            <span
                              className={`rounded px-2 py-0.5 text-[10px] font-semibold uppercase ${
                                m.guardrail_status === "refused"
                                  ? "border border-amber-500/40 bg-amber-500/10 text-amber-300"
                                  : "border border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                              }`}
                            >
                              Guardrail: {m.guardrail_status}
                            </span>
                            <button
                              type="button"
                              onClick={() =>
                                speakingIdx === idx
                                  ? stopSpeaking()
                                  : void playAssistantVoice(
                                      m.text,
                                      idx,
                                      m.replyAudioUrl,
                                      m.detectedLanguage || "en"
                                    )
                              }
                              className="rounded border border-white/15 bg-black/40 px-2 py-0.5 text-[10px] font-medium text-zinc-200 hover:border-white/35"
                            >
                              {speakingIdx === idx ? "Stop Voice" : "Play Voice"}
                            </button>
                          </div>
                        )}
                      </div>
                    ))}

                    {loading && (
                      <div className="mr-10 rounded-xl border border-white/10 bg-white/[0.03] px-3.5 py-2.5 text-xs text-zinc-400">
                        {langMode === "hi"
                          ? "डेटा और आवाज़ तैयार की जा रही है..."
                          : "Processing speech & verifying against ledger..."}
                      </div>
                    )}
                    <div ref={messagesEndRef} />
                  </div>
                )}

                {recording && (
                  <div className="border-t border-white/10 bg-black/60 px-5 py-2.5 text-xs">
                    <div className="flex items-center justify-between text-rose-300">
                      <span className="inline-flex items-center gap-2 font-semibold">
                        <span className="h-2 w-2 animate-pulse rounded-full bg-rose-500" />
                        Listening ({langMode === "auto" ? "HI/EN" : langMode.toUpperCase()}) • {fmtTimer(elapsedSec)}
                      </span>
                      <button
                        type="button"
                        onClick={stopVoiceNote}
                        className="rounded-lg bg-rose-600 px-3 py-1 text-[11px] font-bold text-white hover:bg-rose-500"
                      >
                        Stop &amp; Send
                      </button>
                    </div>
                    {liveCaption && langMode !== "auto" && (
                      <p className="mt-1 truncate text-[11px] text-zinc-300">&ldquo;{liveCaption}&rdquo;</p>
                    )}
                  </div>
                )}

                {voiceError && (
                  <div className="border-t border-rose-500/30 bg-rose-500/10 px-5 py-2 text-[11px] text-rose-300">
                    {voiceError}
                  </div>
                )}

                {/* Bottom Voice + Ask Bar (Mockup 3) */}
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    void send(input);
                  }}
                  className="flex items-center gap-2.5 border-t border-white/10 bg-black/50 p-3.5"
                >
                  <button
                    type="button"
                    onClick={recording ? stopVoiceNote : startVoiceNote}
                    disabled={loading}
                    aria-label={recording ? "Stop voice note" : "Record voice note"}
                    className={`flex h-10 shrink-0 items-center gap-2 rounded-xl border px-3 text-xs font-medium transition ${
                      recording
                        ? "border-rose-400 bg-rose-600 text-white shadow-[0_0_20px_rgba(244,63,94,0.45)]"
                        : voiceReplyEnabled
                        ? "border-sky-400/50 bg-sky-500/10 text-sky-200 shadow-[0_0_16px_rgba(56,189,248,0.2)] hover:border-sky-300"
                        : "border-white/15 bg-white/[0.04] text-zinc-300"
                    } disabled:opacity-50`}
                  >
                    <svg viewBox="0 0 24 24" className="h-4 w-4 fill-none stroke-current" strokeWidth="2">
                      <path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z" />
                      <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
                      <line x1="12" x2="12" y1="19" y2="22" />
                    </svg>
                    <span className="hidden sm:inline">
                      {recording ? "Send" : voiceReplyEnabled ? "Voice: ON" : "Mic"}
                    </span>
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      if (voiceReplyEnabled) stopSpeaking();
                      setVoiceReplyEnabled((v) => !v);
                    }}
                    title="Toggle spoken AI voice reply"
                    className="hidden rounded-xl border border-white/10 bg-white/[0.03] px-2.5 py-2.5 text-[11px] text-zinc-400 hover:text-white md:inline-flex"
                  >
                    {voiceReplyEnabled ? "Audio: ON" : "Audio: OFF"}
                  </button>

                  <input
                    value={input}
                    onChange={(e) => setInput(e.target.value)}
                    placeholder={langMode === "hi" ? "हिंदी या अंग्रेज़ी में पूछें..." : "Ask a new question..."}
                    className="h-10 flex-1 rounded-xl border border-white/15 bg-white/[0.05] px-4 text-xs text-white placeholder-zinc-400 focus:border-white/40 focus:outline-none"
                  />

                  <button
                    type="submit"
                    disabled={loading || recording}
                    className="inline-flex h-10 items-center gap-2 rounded-xl border border-white/40 bg-gradient-to-b from-zinc-100 to-zinc-300 px-4 text-xs font-bold text-zinc-950 shadow-lg transition hover:from-white hover:to-zinc-200 disabled:opacity-50"
                  >
                    <span className="inline-flex h-4 w-4 items-center justify-center rounded bg-zinc-950 text-[9px] font-black text-white">
                      F
                    </span>
                    {loading ? "..." : "Ask"}
                  </button>
                </form>
              </div>

              {/* Right Live Business Context Sidebar (Mockup 3) */}
              <aside className="hidden flex-col gap-4 bg-black/30 p-5 lg:col-span-4 lg:flex">
                <div className="rounded-2xl border border-white/15 bg-white/[0.03] p-4">
                  <p className="text-xs font-semibold text-zinc-200">Business Health</p>
                  <div className="mt-3 flex items-center gap-4">
                    <svg width="82" height="82" viewBox="0 0 82 82" className="shrink-0">
                      <circle cx="41" cy="41" r={ringR} fill="none" stroke="#27272a" strokeWidth="7" />
                      <circle
                        cx="41"
                        cy="41"
                        r={ringR}
                        fill="none"
                        stroke="#f4f4f5"
                        strokeWidth="7"
                        strokeLinecap="round"
                        strokeDasharray={ringC}
                        strokeDashoffset={ringOffset}
                        transform="rotate(-90 41 41)"
                      />
                      <text x="41" y="45" textAnchor="middle" className="fill-white text-base font-extrabold tabular-nums">
                        {scorePct}
                      </text>
                    </svg>
                    <div>
                      <p className="text-base font-bold text-amber-300 tabular-nums">
                        {scorePct}/100
                      </p>
                      <p className="text-xs capitalize text-zinc-400">
                        ({dashCtx?.health_band_label || "watch"})
                      </p>
                    </div>
                  </div>
                </div>

                <div className="rounded-2xl border border-white/15 bg-white/[0.03] p-4">
                  <p className="text-xs font-semibold text-zinc-200">56-Day Cash Position Range</p>
                  <p className="mt-0.5 text-[11px] text-zinc-400">Projected Trend</p>
                  <div className="mt-3 rounded-xl border border-white/10 bg-[#05070c] p-2.5">
                    {miniPath ? (
                      <svg viewBox="0 0 220 90" className="h-24 w-full">
                        <defs>
                          <linearGradient id="miniArea" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="#93c5fd" stopOpacity="0.32" />
                            <stop offset="100%" stopColor="#93c5fd" stopOpacity="0.02" />
                          </linearGradient>
                        </defs>
                        <path d={miniAreaPath} fill="url(#miniArea)" />
                        <path d={miniPath} fill="none" stroke="#e2e8f0" strokeWidth="2" />
                      </svg>
                    ) : (
                      <div className="flex h-24 items-center justify-center text-[11px] text-zinc-500">
                        Loading trend...
                      </div>
                    )}
                    <div className="mt-1 flex justify-between text-[10px] text-zinc-500">
                      <span>Day 1</span>
                      <span>Day 14</span>
                      <span>Day 56</span>
                    </div>
                  </div>
                </div>

                <button
                  type="button"
                  onClick={() => void send("Show my 56-day cash range")}
                  className="rounded-xl border border-white/15 bg-white/[0.04] px-3.5 py-2.5 text-left text-xs text-zinc-200 transition hover:border-white/35 hover:bg-white/[0.08]"
                >
                  Show my 56-day cash range
                </button>
              </aside>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
