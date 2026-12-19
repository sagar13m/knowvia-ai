"use client";

import {
  useCallback, useEffect, useRef, useState,
} from "react";

import {
  Alert, Avatar, Box, Button, Checkbox, Chip, CircularProgress, CssBaseline,
  Dialog, DialogActions, DialogContent, DialogTitle, Divider, Drawer, FormControlLabel,
  IconButton, InputAdornment, Paper, Radio, RadioGroup, Stack, TextField, Tooltip, Typography,
} from "@mui/material";
import { createTheme, ThemeProvider } from "@mui/material/styles";
import {
  AddRounded, AutoAwesomeRounded, ChatBubbleOutlineRounded, CloudUploadRounded,
  ContentCopyRounded, DeleteOutlineRounded, DescriptionOutlined,
  FilterListRounded, FolderOpenRounded, HistoryRounded, LogoutRounded, MenuRounded,
  RefreshRounded, SearchRounded, SendRounded, StopRounded,
} from "@mui/icons-material";
import { useAuth } from "./providers";
import AuthScreen from "./auth-screen";
import { readAskStream, type AskResponse, type StreamDraft, type SourceOut } from "./stream-client";

import { citationParts } from "./citation-links";
import UsagePanel, { type UsageSummary } from "./usage-panel";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const MAX_FILE_SIZE = 10 * 1024 * 1024;
const MAX_SELECTED_DOCUMENTS = 50;
const FILE_EXTENSIONS = ["pdf", "docx", "txt", "md"];

type DocumentOut = {
  id: number; filename: string; chunk_count: number;
  page_count?: number | null;
  ocr_page_count?: number | null;
  unindexed_page_count?: number | null;
};
type ChatTurn = {
  id: number;
  question: string;
  response?: AskResponse;
  draft?: StreamDraft;
  error?: string;
  stopped?: boolean;
};
type ConversationOut = { id: number; title: string; updated_at: string };
type ConversationDetail = ConversationOut & { turns: ChatTurn[] };
type Notice = { severity: "success" | "error" | "warning" | "info"; message: string };
type DeleteTarget =
  | { kind: "document"; id: number; label: string }
  | { kind: "conversation"; id: number; label: string };

const theme = createTheme({
  palette: {
    mode: "light",
    primary: { main: "#5856D6", light: "#7775EA", dark: "#4543AC" },
    secondary: { main: "#0D9488" },
    background: { default: "#F6F7FB", paper: "#FFFFFF" },
    text: { primary: "#172033", secondary: "#667085" },
    divider: "#E7EAF0",
  },
  typography: {
    fontFamily: 'Inter, "Segoe UI", Arial, sans-serif',
    h4: { fontWeight: 750, letterSpacing: "-1px" },
    h5: { fontWeight: 700, letterSpacing: "-0.5px" },
    h6: { fontWeight: 700 },
    button: { fontWeight: 600, textTransform: "none" },
  },
  shape: { borderRadius: 10 },
  components: {
    MuiButton: {
      defaultProps: { disableElevation: true },
      styleOverrides: { root: { borderRadius: 10, padding: "10px 16px" } },
    },
    MuiPaper: { styleOverrides: { root: { backgroundImage: "none" } } },
    MuiOutlinedInput: { styleOverrides: { root: { borderRadius: 10 } } },
    MuiChip: { styleOverrides: { root: { fontWeight: 600 } } },
  },
});

async function readApiError(response: Response): Promise<string> {
  if (response.status === 401) return "Your session has expired. Sign in again.";
  try {
    const data = await response.json();
    if (typeof data.detail === "string") return data.detail;
  } catch {
    // Use a generic error if the server did not return JSON.
  }
  return `Request failed (${response.status}).`;
}

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

function dateLabel(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? ""
    : date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export default function Home() {
  const auth = useAuth();

  return (
    <ThemeProvider theme={theme}>
      <CssBaseline />
      {auth.isLoading ? (
        <Box sx={{ minHeight: "100dvh", display: "grid", placeItems: "center" }}>
          <Stack alignItems="center" spacing={2}>
            <CircularProgress size={30} />
            <Typography color="text.secondary">Loading Knowvia AI…</Typography>
          </Stack>
        </Box>
      ) : auth.user ? (
        <KnowledgeWorkspace key={auth.user.sub} />
      ) : (
        <AuthScreen />
      )}
    </ThemeProvider>
  );
}

function sourcePageLabel(source: SourceOut): string | null {
  if (typeof source.page_number === "number" && Number.isSafeInteger(source.page_number) && source.page_number > 0) {
    return `Page ${source.page_number}`;
  }
  return source.document.toLowerCase().endsWith(".pdf") ? "Page unavailable" : null;
}

function SourceProvenance({ source }: { source: SourceOut }) {
  const page = sourcePageLabel(source);
  return <>
    {page && <Chip size="small" color={source.page_number ? "primary" : "default"} variant="outlined" label={page} />}
    {source.extraction_method === "ocr" && <Tooltip title="Text recognized from a rendered scan; verify against the original"><Chip size="small" color="secondary" variant="outlined" label="OCR text" /></Tooltip>}
    {source.extraction_method === "pdf_text" && <Chip size="small" variant="outlined" label="PDF text" />}
  </>;
}

function KnowledgeWorkspace() {
  const auth = useAuth();
  const userSub = auth.user?.sub;
  const getAccessToken = auth.getAccessToken;

  const [documents, setDocuments] = useState<DocumentOut[]>([]);
  // null means all owned documents; an explicit array restricts retrieval.
  const [scopeIds, setScopeIds] = useState<number[] | null>(null);
  const [scopeOpen, setScopeOpen] = useState(false);
  const [scopeDraftMode, setScopeDraftMode] = useState<"all" | "selected">("all");
  const [scopeDraftIds, setScopeDraftIds] = useState<number[]>([]);
  const [scopeSearch, setScopeSearch] = useState("");
  const [conversations, setConversations] = useState<ConversationOut[]>([]);
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [selectedTurnId, setSelectedTurnId] = useState<number | null>(null);
  const [citationTarget, setCitationTarget] = useState<{ source: SourceOut; index: number } | null>(null);
  const [question, setQuestion] = useState("");
  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState<Notice | null>(null);
  const [loadingDocuments, setLoadingDocuments] = useState(true);
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [usageLoading, setUsageLoading] = useState(false);
  const [usageError, setUsageError] = useState("");
  const [loadingHistory, setLoadingHistory] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [asking, setAsking] = useState(false);
  const [canStop, setCanStop] = useState(false);
  const [switching, setSwitching] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [apiStatus, setApiStatus] = useState<"checking" | "online" | "offline">("checking");
  const [deleteTarget, setDeleteTarget] = useState<DeleteTarget | null>(null);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const chatEndRef = useRef<HTMLDivElement>(null);
  const sourcesRef = useRef<HTMLDivElement>(null);
  const nextTemporaryId = useRef(-1);
  const requestBusy = useRef(false);
  const streamController = useRef<AbortController | null>(null);
  const uploadBusy = useRef(false);

  const busy = asking || switching || deleting;
  const availableIds = new Set(documents.map(document => document.id));
  const missingScopeIds = scopeIds?.filter(id => !availableIds.has(id)) ?? [];
  const scopeReady = scopeIds === null || (scopeIds.length > 0 && missingScopeIds.length === 0);
  const scopeLabel = scopeIds === null ? "All documents" : `${scopeIds.length} selected`;

  function openScopeDialog() {
    if (busy || uploading || loadingDocuments) return;
    setScopeDraftMode(scopeIds === null ? "all" : "selected");
    setScopeDraftIds(scopeIds?.filter(id => availableIds.has(id)) ?? []);
    setScopeSearch("");
    setScopeOpen(true);
  }

  function toggleScopeDraft(id: number) {
    setScopeDraftIds(previous => {
      if (previous.includes(id)) return previous.filter(item => item !== id);
      if (previous.length >= MAX_SELECTED_DOCUMENTS) return previous;
      return [...previous, id];
    });
  }

  function applyScope() {
    if (scopeDraftMode === "selected" && (scopeDraftIds.length === 0 || scopeDraftIds.some(id => !availableIds.has(id)))) return;
    setScopeIds(scopeDraftMode === "all" ? null : [...scopeDraftIds]);
    setScopeOpen(false);
  }

  const apiFetch = useCallback(async (url: string, options: RequestInit = {}) => {
    if (!userSub) throw new Error("Authentication required.");
    const token = await getAccessToken(userSub);
    const headers = new Headers(options.headers);
    headers.set("Authorization", `Bearer ${token}`);
    return fetch(url, { ...options, headers, cache: "no-store" });
  }, [userSub, getAccessToken]);

  const loadUsage = useCallback(async () => {
    setUsageLoading(true);
    setUsageError("");
    try {
      const response = await apiFetch(`${API_URL}/usage`);
      if (!response.ok) throw new Error(await readApiError(response));
      setUsage(await response.json());
    } catch (error) {
      setUsageError(errorMessage(error, "Unable to refresh usage."));
    } finally {
      setUsageLoading(false);
    }
  }, [apiFetch]);

  const loadDocuments = useCallback(async () => {
    setLoadingDocuments(true);
    try {
      const response = await apiFetch(`${API_URL}/documents`);
      if (response.status === 429) {
        setApiStatus("online");
        setNotice({ severity: "warning", message: await readApiError(response) });
        return;
      }
      if (!response.ok) throw new Error(await readApiError(response));
      setDocuments(await response.json());
      setApiStatus("online");
    } catch (error) {
      setApiStatus("offline");
      setNotice({ severity: "error", message: errorMessage(error, "Unable to load documents.") });
    } finally {
      setLoadingDocuments(false);
    }
  }, [apiFetch]);

  const loadConversations = useCallback(async () => {
    setLoadingHistory(true);
    try {
      const response = await apiFetch(`${API_URL}/conversations`);
      if (!response.ok) throw new Error(await readApiError(response));
      setConversations(await response.json());
    } catch (error) {
      setNotice({ severity: "error", message: errorMessage(error, "Unable to load conversations.") });
    } finally {
      setLoadingHistory(false);
    }
  }, [apiFetch]);

  useEffect(() => {
    void loadDocuments();
    void loadConversations();
    void loadUsage();
  }, [loadDocuments, loadConversations, loadUsage]);

  useEffect(() => {
    // Avoid queuing smooth-scroll animations for every incoming text chunk.
    if (turns.length) {
      chatEndRef.current?.scrollIntoView({ behavior: asking ? "auto" : "smooth", block: "nearest" });
    }
  }, [turns, asking]);

  useEffect(() => () => { streamController.current?.abort(); }, []);

  function stopGeneration() {
    streamController.current?.abort();
    setCanStop(false);
  }

  const handleSignOut = async () => {
    stopGeneration();
    try {
      await auth.signOut();
    } catch (error) {
      setNotice({ severity: "error", message: errorMessage(error, "Sign-out failed.") });
    }
  };

  function handleNewChat() {
    if (requestBusy.current) return;
    setConversationId(null);
    setTurns([]);
    setScopeIds(null);
    setQuestion("");
    setSelectedTurnId(null);
    setMobileOpen(false);
  }

  const handleUpload = async (file: File) => {
    if (uploadBusy.current || requestBusy.current) return;
    const extension = file.name.split(".").pop()?.toLowerCase() || "";
    if (!FILE_EXTENSIONS.includes(extension)) {
      setNotice({ severity: "error", message: "Choose a PDF, DOCX, TXT or Markdown file." });
      return;
    }
    if (file.size === 0 || file.size > MAX_FILE_SIZE) {
      setNotice({ severity: "error", message: "Choose a non-empty file no larger than 10 MB." });
      return;
    }
    uploadBusy.current = true;
    setUploading(true);
    setNotice(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const response = await apiFetch(`${API_URL}/documents/upload`, {
        method: "POST", body: form,
      });
      if (response.status === 409) {
        setNotice({ severity: "info", message: await readApiError(response) });
        return;
      }
      if (!response.ok) throw new Error(await readApiError(response));
      const uploaded: DocumentOut = await response.json();
      const detail = typeof uploaded.page_count === "number"
        ? ` ${uploaded.page_count} PDF pages; ${uploaded.ocr_page_count ?? 0} indexed via OCR.`
        : "";
      const missed = uploaded.unindexed_page_count ?? 0;
      setNotice({ severity: missed > 0 ? "warning" : "success", message: `${file.name} uploaded and indexed.${detail}${missed > 0 ? ` ${missed} page(s) contained no readable text and were not indexed.` : ""}` });
      await loadDocuments();
    } catch (error) {
      setNotice({ severity: "error", message: errorMessage(error, "Document upload failed.") });
    } finally {
      uploadBusy.current = false;
      setUploading(false);
      void loadUsage();
    }
  };

  const handleAsk = async () => {
    const cleanedQuestion = question.trim();
    if (!cleanedQuestion || requestBusy.current || uploadBusy.current || loadingDocuments) return;
    if (!scopeReady) {
      setNotice({ severity: "warning", message: "One or more selected documents are unavailable. Update your search scope." });
      return;
    }
    if (cleanedQuestion.length > 2000) {
      setNotice({ severity: "warning", message: "Questions must be 2,000 characters or fewer." });
      return;
    }
    if (documents.length === 0) {
      setNotice({ severity: "warning", message: "Upload a document before asking a question." });
      return;
    }

    requestBusy.current = true;
    const pendingId = nextTemporaryId.current--;
    const controller = new AbortController();
    streamController.current = controller;
    setCanStop(true);
    setQuestion("");
    setAsking(true);
    setNotice(null);
    setSelectedTurnId(pendingId);
    setTurns(previous => [...previous, { id: pendingId, question: cleanedQuestion }]);

    try {
      const response = await apiFetch(`${API_URL}/ask/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Accept": "application/x-ndjson" },
        signal: controller.signal,
        body: JSON.stringify({
          question: cleanedQuestion,
          top_k: 4,
          conversation_id: conversationId,
          document_ids: scopeIds,
        }),
      });
      if (!response.ok) throw new Error(await readApiError(response));
      const data = await readAskStream(response, {
        onMeta(meta) {
          setTurns(previous => previous.map(turn => turn.id === pendingId
            ? { ...turn, draft: { ...meta, answer: "" } } : turn));
        },
        onDelta(text) {
          setTurns(previous => previous.map(turn => turn.id === pendingId && turn.draft
            ? { ...turn, draft: { ...turn.draft, answer: turn.draft.answer + text } } : turn));
        },
      });
      // No response is marked saved until the server sends its committed IDs.
      setCanStop(false);
      streamController.current = null;
      const savedConversationId = data.conversation_id;
      const savedTurnId = data.turn_id;
      if (typeof savedConversationId !== "number" || typeof savedTurnId !== "number") {
        throw new Error("Conversation was not confirmed as saved. Check the backend update.");
      }

      setConversationId(savedConversationId);
      setTurns(previous => previous.map(turn =>
        turn.id === pendingId ? { ...turn, id: savedTurnId, response: data, draft: undefined } : turn
      ));
      setSelectedTurnId(previous => previous === pendingId ? savedTurnId : previous);
      await loadConversations();
    } catch (error) {
      setTurns(previous => previous.map(turn =>
        turn.id === pendingId
          ? { ...turn, stopped: controller.signal.aborted,
              error: controller.signal.aborted
                ? "Generation stopped. Saving was not confirmed; refresh history if necessary."
                : errorMessage(error, "Unable to generate or save an answer.") }
          : turn
      ));
      // The server may have committed a completed turn just before a disconnect.
      await loadConversations();
    } finally {
      if (streamController.current === controller) streamController.current = null;
      setCanStop(false);
      requestBusy.current = false;
      setAsking(false);
      void loadUsage();
    }
  };

  const handleOpenConversation = async (id: number) => {
    if (requestBusy.current) return;
    requestBusy.current = true;
    setSwitching(true);
    setNotice(null);
    try {
      const response = await apiFetch(`${API_URL}/conversations/${id}`);
      if (!response.ok) throw new Error(await readApiError(response));
      const data: ConversationDetail = await response.json();
      setConversationId(data.id);
      setTurns(data.turns);
      const lastTurn = data.turns[data.turns.length - 1];
      setScopeIds(lastTurn?.response?.document_ids ?? null);
      setSelectedTurnId(lastTurn?.id ?? null);
      setQuestion("");
      setMobileOpen(false);
    } catch (error) {
      setNotice({ severity: "error", message: errorMessage(error, "Unable to open conversation.") });
    } finally {
      requestBusy.current = false;
      setSwitching(false);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget || requestBusy.current || uploadBusy.current) return;
    requestBusy.current = true;
    setDeleting(true);
    try {
      const collection = deleteTarget.kind === "document" ? "documents" : "conversations";
      const response = await apiFetch(`${API_URL}/${collection}/${deleteTarget.id}`, { method: "DELETE" });
      if (!response.ok) throw new Error(await readApiError(response));
      if (deleteTarget.kind === "document") {
        await loadDocuments();
        void loadUsage();
      } else {
        if (conversationId === deleteTarget.id) {
          setConversationId(null);
          setTurns([]);
          setScopeIds(null);
          setQuestion("");
          setSelectedTurnId(null);
        }
        await loadConversations();
      }
      setNotice({ severity: "success", message: `${deleteTarget.kind === "document" ? "Document" : "Conversation"} deleted.` });
      setDeleteTarget(null);
    } catch (error) {
      setNotice({ severity: "error", message: errorMessage(error, "Unable to delete this item.") });
    } finally {
      requestBusy.current = false;
      setDeleting(false);
    }
  };

  const handleCopy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setNotice({ severity: "success", message: "Answer copied to clipboard." });
    } catch {
      setNotice({ severity: "error", message: "Unable to copy the answer." });
    }
  };

  const filteredDocuments = documents.filter(document =>
    document.filename.toLowerCase().includes(search.toLowerCase())
  );
  const totalChunks = documents.reduce((total, document) => total + document.chunk_count, 0);
  const selectedTurn = turns.find(turn => turn.id === selectedTurnId);
  const activeSources = selectedTurn?.response?.sources ?? selectedTurn?.draft?.sources ?? [];
  const retrievalMethod = selectedTurn?.response?.retrieval_method ?? selectedTurn?.draft?.retrieval_method;
  const activeTitle = conversations.find(item => item.id === conversationId)?.title;
  const accountName = String(auth.user?.email || auth.user?.name || "Signed-in user");

  const sidebar = (
    <Stack spacing={2.5} sx={{ height: { xs: "100%", md: "100dvh" }, p: 2.5, overflowY: "auto", bgcolor: "background.paper" }}>
      <Stack direction="row" spacing={1.5} alignItems="center">
        <Avatar variant="rounded" sx={{ width: 44, height: 44, bgcolor: "primary.main" }}>
          <AutoAwesomeRounded />
        </Avatar>
        <Box>
          <Typography variant="h6" lineHeight={1.2}>Knowvia AI</Typography>
          <Typography variant="caption" color="text.secondary">Knowledge workspace</Typography>
        </Box>
      </Stack>

      <Button fullWidth variant="contained" startIcon={<AddRounded />} disabled={busy} onClick={handleNewChat}>
        New conversation
      </Button>
      <Button fullWidth variant="outlined" href="/evaluation" disabled={busy || uploading} startIcon={<DescriptionOutlined />}>
        RAG evaluation
      </Button>

      <Box>
        <Stack direction="row" alignItems="center" justifyContent="space-between" sx={{ mb: 1.5 }}>
          <Typography variant="subtitle2" fontWeight={700}>Conversations</Typography>
          <Tooltip title="Refresh conversations">
            <span><IconButton size="small" aria-label="Refresh conversations" disabled={loadingHistory || busy} onClick={() => void loadConversations()}>
              <RefreshRounded fontSize="small" />
            </IconButton></span>
          </Tooltip>
        </Stack>
        {loadingHistory && conversations.length === 0 ? (
          <Box sx={{ p: 1.5, textAlign: "center" }}><CircularProgress size={20} /></Box>
        ) : conversations.length === 0 ? (
          <Typography variant="body2" color="text.secondary">Your saved chats will appear here.</Typography>
        ) : (
          <Stack spacing={0.75} sx={{ maxHeight: 300, overflowY: "auto" }}>
            {conversations.map(item => (
              <Box key={item.id} sx={{
                display: "flex", alignItems: "center", minWidth: 0,
                border: "1px solid", borderColor: conversationId === item.id ? "primary.light" : "divider",
                bgcolor: conversationId === item.id ? "#F0EFFF" : "background.paper", borderRadius: 1.25,
              }}>
                <Button
                  fullWidth
                  disabled={busy}
                  onClick={() => void handleOpenConversation(item.id)}
                  startIcon={<ChatBubbleOutlineRounded fontSize="small" />}
                  sx={{ minWidth: 0, color: "text.primary", justifyContent: "flex-start", textAlign: "left", px: 1, py: 1 }}
                >
                  <Box sx={{ minWidth: 0, flex: 1 }}>
                    <Typography variant="body2" fontWeight={600} noWrap title={item.title}>{item.title}</Typography>
                    <Typography variant="caption" color="text.secondary">{dateLabel(item.updated_at)}</Typography>
                  </Box>
                </Button>
                <Tooltip title="Delete conversation">
                  <span><IconButton aria-label={`Delete conversation ${item.title}`} disabled={busy || uploading} size="small" onClick={() =>
                    setDeleteTarget({ kind: "conversation", id: item.id, label: item.title })
                  }>
                    <DeleteOutlineRounded fontSize="small" color="action" />
                  </IconButton></span>
                </Tooltip>
              </Box>
            ))}
          </Stack>
        )}
      </Box>

      <Divider />

      <Box>
        <Stack direction="row" alignItems="center" justifyContent="space-between" sx={{ mb: 1.5 }}>
          <Typography variant="subtitle2" fontWeight={700}>Your documents</Typography>
          <Chip size="small" label={documents.length} />
        </Stack>
        <TextField
          fullWidth size="small" placeholder="Find a document" value={search}
          onChange={event => setSearch(event.target.value)}
          slotProps={{ input: { startAdornment: (
            <InputAdornment position="start"><SearchRounded fontSize="small" color="action" /></InputAdornment>
          ) } }}
        />
        <Box onDragOver={event => event.preventDefault()} onDrop={event => {
          event.preventDefault();
          const file = event.dataTransfer.files[0];
          if (file) void handleUpload(file);
        }} sx={{ mt: 1.5, p: 2, textAlign: "center", border: "1px dashed", borderColor: "primary.light", borderRadius: 1.5, bgcolor: "#F8F8FF" }}>
          {uploading ? <CircularProgress size={22} /> : <CloudUploadRounded color="primary" sx={{ fontSize: 26 }} />}
          <Typography variant="body2" fontWeight={600} sx={{ mt: 0.5 }}>{uploading ? "Processing..." : "Drop a document here"}</Typography>
          <Typography variant="caption" display="block" color="text.secondary">PDF, DOCX, TXT, MD · Up to 10 MB</Typography>
          <Typography variant="caption" display="block" color="text.secondary">PDFs: 100 pages max · up to 20 OCR pages</Typography>
          <Button variant="outlined" size="small" sx={{ mt: 1 }} disabled={uploading || busy} onClick={() => fileInputRef.current?.click()}>Browse files</Button>
        </Box>

        <Stack direction="row" alignItems="center" justifyContent="space-between" sx={{ mt: 2, mb: 0.5 }}>
          <Typography variant="caption" color="text.secondary">{totalChunks} indexed chunks</Typography>
          <Tooltip title="Refresh documents">
            <span><IconButton size="small" aria-label="Refresh documents" disabled={loadingDocuments || uploading} onClick={() => void loadDocuments()}><RefreshRounded fontSize="small" /></IconButton></span>
          </Tooltip>
        </Stack>
        {loadingDocuments && documents.length === 0 ? (
          <Box sx={{ p: 2, textAlign: "center" }}><CircularProgress size={22} /></Box>
        ) : filteredDocuments.length === 0 ? (
          <Stack alignItems="center" spacing={0.7} sx={{ py: 2, color: "text.secondary" }}>
            <FolderOpenRounded />
            <Typography variant="body2">{search ? "No matching documents" : "No documents uploaded"}</Typography>
          </Stack>
        ) : (
          <Stack spacing={0.8} sx={{ maxHeight: 270, overflowY: "auto" }}>
            {filteredDocuments.map(document => (
              <Paper variant="outlined" key={document.id} sx={{ p: 1, display: "flex", alignItems: "center", gap: 1 }}>
                <Avatar variant="rounded" sx={{ width: 34, height: 34, bgcolor: "#EEEDFF", color: "primary.main" }}><DescriptionOutlined fontSize="small" /></Avatar>
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <Typography variant="body2" fontWeight={600} noWrap title={document.filename}>{document.filename}</Typography>
                  <Typography variant="caption" color="text.secondary">{document.chunk_count} chunks{typeof document.page_count === "number" ? ` · ${document.page_count} pages` : ""}</Typography>
                  {typeof document.ocr_page_count === "number" && document.ocr_page_count > 0 && <Typography variant="caption" display="block" color="secondary.main">{document.ocr_page_count} OCR pages</Typography>}
                  {typeof document.unindexed_page_count === "number" && document.unindexed_page_count > 0 && <Typography variant="caption" display="block" color="warning.dark">{document.unindexed_page_count} pages not indexed</Typography>}
                </Box>
                <Tooltip title="Delete document">
                  <span><IconButton size="small" color="error" aria-label={`Delete ${document.filename}`} disabled={busy || uploading} onClick={() =>
                    setDeleteTarget({ kind: "document", id: document.id, label: document.filename })
                  }><DeleteOutlineRounded fontSize="small" /></IconButton></span>
                </Tooltip>
              </Paper>
            ))}
          </Stack>
        )}
      </Box>

      <UsagePanel usage={usage} error={usageError} loading={usageLoading} onRefresh={() => void loadUsage()} />
      <Box sx={{ flexGrow: 1 }} />
      <Divider />
      <Stack direction="row" spacing={1} alignItems="center">
        <Avatar sx={{ bgcolor: "#E8F5F3", color: "secondary.main", width: 36, height: 36 }}>{accountName.charAt(0).toUpperCase()}</Avatar>
        <Box sx={{ minWidth: 0, flex: 1 }}>
          <Typography variant="body2" fontWeight={600} noWrap title={accountName}>{accountName}</Typography>
          <Typography variant="caption" color="text.secondary">Private workspace</Typography>
        </Box>
        <Tooltip title="Sign out">
          <IconButton aria-label="Sign out" onClick={() => void handleSignOut()}><LogoutRounded fontSize="small" /></IconButton>
        </Tooltip>
      </Stack>
    </Stack>
  );

  return (
    <>
      <input ref={fileInputRef} type="file" accept=".pdf,.docx,.txt,.md" hidden onChange={event => {
        const file = event.target.files?.[0];
        event.target.value = "";
        if (file) void handleUpload(file);
      }} />

      <Box sx={{ display: "flex", minHeight: "100dvh", bgcolor: "background.default" }}>
        <Box component="aside" sx={{
          display: { xs: "none", md: "block" }, width: 285, flexShrink: 0,
          borderRight: "1px solid", borderColor: "divider", position: "sticky", top: 0, height: "100dvh",
        }}>{sidebar}</Box>
        <Drawer open={mobileOpen} onClose={() => setMobileOpen(false)}
          slotProps={{ paper: { sx: { width: 295, maxWidth: "90vw" } } }}>{sidebar}</Drawer>

        <Box component="main" sx={{ flex: 1, minWidth: 0 }}>
          <Paper square elevation={0} sx={{ px: { xs: 2, sm: 3 }, py: 2, borderBottom: "1px solid", borderColor: "divider" }}>
            <Stack direction="row" justifyContent="space-between" alignItems="center" spacing={1}>
              <Stack direction="row" spacing={1} alignItems="center" sx={{ minWidth: 0 }}>
                <IconButton aria-label="Open navigation" onClick={() => setMobileOpen(true)} sx={{ display: { xs: "inline-flex", md: "none" } }}><MenuRounded /></IconButton>
                <Box sx={{ minWidth: 0 }}>
                  <Typography variant="h6" noWrap sx={{ fontSize: { xs: 17, md: 20 } }}>
                    {activeTitle || "Knowledge Assistant"}
                  </Typography>
                  <Typography variant="body2" color="text.secondary" sx={{ display: { xs: "none", sm: "block" } }}>
                    {conversationId ? "Saved conversation" : "Ask questions based on your documents"}
                  </Typography>
                </Box>
              </Stack>
              <Chip size="small" variant="outlined"
                label={apiStatus === "online" ? "API connected" : apiStatus === "offline" ? "API offline" : "Connecting"}
                color={apiStatus === "online" ? "success" : apiStatus === "offline" ? "error" : "default"}
              />
            </Stack>
          </Paper>

          <Box sx={{ p: { xs: 1.5, sm: 3 } }}>
            {notice && <Alert sx={{ mb: 2 }} severity={notice.severity} onClose={() => setNotice(null)}>{notice.message}</Alert>}
            {apiStatus === "offline" && <Alert severity="warning" sx={{ mb: 2 }} action={
              <Button color="inherit" size="small" onClick={() => void loadDocuments()}>Retry</Button>
            }>Unable to access the backend. Verify the service and your session.</Alert>}

            <Box sx={{ display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", lg: "minmax(0, 1fr) 300px" }, gap: 2.5, alignItems: "start" }}>
              <Paper variant="outlined" sx={{
                display: "flex", flexDirection: "column", minWidth: 0, overflow: "hidden",
                minHeight: { xs: 560, lg: "calc(100dvh - 130px)" }, borderRadius: 2,
              }}>
                <Box sx={{ flex: 1, p: { xs: 2, sm: 3 } }}>
                  {switching ? (
                    <Stack spacing={2} alignItems="center" sx={{ py: 9 }}><CircularProgress /><Typography color="text.secondary">Opening conversation…</Typography></Stack>
                  ) : turns.length === 0 ? (
                    <Stack spacing={2.5} alignItems="center" justifyContent="center" sx={{ maxWidth: 580, mx: "auto", py: { xs: 5, md: 9 } }}>
                      <Avatar variant="rounded" sx={{ width: 64, height: 64, bgcolor: "#EEEDFF", color: "primary.main", borderRadius: 2 }}><AutoAwesomeRounded sx={{ fontSize: 32 }} /></Avatar>
                      <Typography variant="h4" textAlign="center" sx={{ fontSize: { xs: 25, md: 32 } }}>Discover your knowledge</Typography>
                      <Typography color="text.secondary" textAlign="center">Upload documents, explore grounded answers, and return to saved conversations.</Typography>
                      <Stack direction="row" spacing={1}><Chip label={`${documents.length} documents`} variant="outlined" /><Chip icon={<HistoryRounded />} label={`${conversations.length} saved chats`} variant="outlined" /></Stack>
                      <Box sx={{ width: "100%", display: "grid", gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" }, gap: 1.5 }}>
                        {["Summarize the main points.", "What are the key findings?", "Explain important concepts.", "What conclusions can be drawn?"].map(prompt => (
                          <Paper key={prompt} component="button" type="button" variant="outlined" className="prompt-card" onClick={() => setQuestion(prompt)}
                            sx={{ p: 2, cursor: "pointer", textAlign: "left", fontFamily: "inherit", color: "text.primary", display: "flex", alignItems: "center", gap: 1, "&:hover": { borderColor: "primary.main" } }}>
                            <ChatBubbleOutlineRounded fontSize="small" color="primary" /><Typography variant="body2">{prompt}</Typography>
                          </Paper>
                        ))}
                      </Box>
                    </Stack>
                  ) : (
                    <Stack spacing={4}>
                      {turns.map(turn => (
                        <Box key={turn.id}>
                          <Stack direction="row" spacing={1.5} alignItems="flex-start" justifyContent="flex-end" sx={{ mb: 2.5 }}>
                            <Box sx={{ maxWidth: "85%", p: 1.8, bgcolor: "#EEEDFF", borderRadius: 2 }}>
                              <Typography sx={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{turn.question}</Typography>
                            </Box>
                            <Avatar sx={{ width: 34, height: 34, fontSize: 12, bgcolor: "primary.main" }}>You</Avatar>
                          </Stack>
                          <Stack direction="row" spacing={1.5} alignItems="flex-start">
                            <Avatar variant="rounded" sx={{ width: 36, height: 36, bgcolor: "#EEEDFF", color: "primary.main" }}><AutoAwesomeRounded fontSize="small" /></Avatar>
                            <Box sx={{ flex: 1, minWidth: 0 }}>
                              <Typography variant="subtitle2" fontWeight={700} sx={{ mb: 1 }}>Knowvia AI</Typography>
                              {turn.response ? (
                                <>
                                  <Typography component="div" sx={{ lineHeight: 1.85, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
                                    {turn.response.used_llm ? citationParts(turn.response.answer, turn.response.sources.length).map((part, i) => (
                                      part.sourceIndex === undefined
                                        ? <span key={i}>{part.text}</span>
                                        : <Box key={i} component="button" type="button" onClick={() => {
                                            const source = turn.response!.sources[part.sourceIndex!];
                                            setSelectedTurnId(turn.id);
                                            setCitationTarget({ source, index: part.sourceIndex! });
                                          }} aria-label={`Inspect ${part.text}`}
                                          sx={{ display: "inline", border: 0, borderRadius: 0.8, p: "2px 5px", mx: 0.25, bgcolor: "#EEEDFF", color: "primary.dark", font: "inherit", fontSize: "0.85em", fontWeight: 700, cursor: "pointer", "&:hover": { bgcolor: "#DDDBFF" }, "&:focus-visible": { outline: "2px solid", outlineColor: "primary.main" } }}>{part.text}</Box>
                                    )) : turn.response.answer}
                                  </Typography>
                                  {turn.response.query_rewrite_method && turn.response.query_rewrite_method !== "direct" && turn.response.retrieval_query && (
                                    <Box sx={{ mt: 1.5, px: 1.5, py: 1, borderLeft: "2px solid", borderColor: "primary.light", bgcolor: "#F8F8FF" }}>
                                      <Typography variant="caption" fontWeight={700} color="primary.dark">{turn.response.query_rewrite_method === "llm" ? "Context-aware search" : "Context-assisted search (fallback)"}</Typography>
                                      <Typography variant="body2" color="text.secondary" sx={{ overflowWrap: "anywhere" }}>{turn.response.retrieval_query}</Typography>
                                    </Box>
                                  )}
                                  <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center" sx={{ mt: 1.5 }}>
                                    <Chip size="small" variant="outlined" color={turn.response.used_llm ? "primary" : "default"} label={turn.response.used_llm ? "AI-generated" : "Retrieved excerpts"} />
                                    {turn.response.document_ids && <Chip size="small" variant="outlined" label={`${turn.response.document_ids.length} selected ${turn.response.document_ids.length === 1 ? "document" : "documents"}`} />}
                                    <Button size="small" onClick={() => {
                                      setSelectedTurnId(turn.id);
                                      sourcesRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
                                    }}>View {turn.response.sources.length} sources</Button>
                                    <Tooltip title="Copy answer"><IconButton aria-label="Copy answer" size="small" onClick={() => void handleCopy(turn.response!.answer)}><ContentCopyRounded fontSize="small" /></IconButton></Tooltip>
                                  </Stack>
                                </>
                              ) : (
                                <Stack spacing={1.5}>
                                  {turn.draft?.answer && <Typography sx={{ lineHeight: 1.85, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{turn.draft.answer}</Typography>}
                                  {turn.draft?.sources.length ? (
                                    <Button size="small" sx={{ alignSelf: "flex-start" }} onClick={() => {
                                      setSelectedTurnId(turn.id);
                                      sourcesRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
                                    }}>View {turn.draft.sources.length} retrieved sources</Button>
                                  ) : null}
                                  {turn.error ? (
                                    <Alert severity={turn.stopped ? "info" : "error"}>{turn.error}</Alert>
                                  ) : (
                                    <Stack direction="row" alignItems="center" spacing={1.2}>
                                      <CircularProgress size={18} />
                                      <Typography color="text.secondary" variant="body2">{turn.draft ? "Generating answer…" : "Understanding your question and searching documents…"}</Typography>
                                    </Stack>
                                  )}
                                </Stack>
                              )}
                            </Box>
                          </Stack>
                        </Box>
                      ))}
                      <div ref={chatEndRef} />
                    </Stack>
                  )}
                </Box>

                <Box sx={{ p: { xs: 1.5, sm: 2.5 }, borderTop: "1px solid", borderColor: "divider" }}>
                  {!loadingDocuments && !scopeReady && <Alert severity="warning" sx={{ mb: 1.5 }}>A previously selected document is unavailable. Update the search scope before sending.</Alert>}
                  <Paper variant="outlined" sx={{ p: 1, borderRadius: 2 }}>
                    <TextField multiline minRows={2} maxRows={6} variant="standard" fullWidth
                      placeholder="Ask anything about your documents…" value={question}
                      onChange={event => setQuestion(event.target.value)}
                      onKeyDown={event => {
                        if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                          event.preventDefault();
                          void handleAsk();
                        }
                      }}
                      slotProps={{ input: { disableUnderline: true }, htmlInput: { maxLength: 2000 } }}
                      sx={{ px: 1, py: 0.5 }}
                    />
                    <Stack direction="row" alignItems="center" justifyContent="space-between" spacing={1}>
                      <Button size="small" variant="outlined" startIcon={<FilterListRounded fontSize="small" />} disabled={busy || uploading || loadingDocuments} onClick={openScopeDialog} aria-label={`Search scope: ${scopeLabel}`} sx={{ textAlign: "left" }}>
                        {scopeLabel}
                      </Button>
                      {asking ? (
                        <Button variant="outlined" color="error" startIcon={canStop ? <StopRounded /> : <CircularProgress size={16} color="inherit" />} disabled={!canStop} onClick={stopGeneration}>
                          {canStop ? "Stop generating" : "Finishing…"}
                        </Button>
                      ) : (
                        <Button variant="contained" endIcon={<SendRounded />}
                          disabled={!question.trim() || busy || uploading || loadingDocuments || documents.length === 0 || !scopeReady} onClick={() => void handleAsk()}>
                          Ask AI
                        </Button>
                      )}
                    </Stack>
                  </Paper>
                  <Typography variant="caption" display="block" color="text.secondary" textAlign="center" sx={{ mt: 1.5 }}>
                    Follow-up questions use recent conversation context within the same document scope.
                  </Typography>
                </Box>
              </Paper>

              <Paper ref={sourcesRef} variant="outlined" sx={{ p: 2.2, minWidth: 0, borderRadius: 2, position: { lg: "sticky" }, top: 20, maxHeight: { lg: "calc(100dvh - 40px)" }, overflowY: "auto" }}>
                <Stack direction="row" alignItems="center" justifyContent="space-between">
                  <Typography variant="h6" fontSize={17}>Sources</Typography><Chip size="small" label={activeSources.length} />
                </Stack>
                <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5, mb: 2 }}>Document excerpts supporting the selected answer.</Typography>
                {retrievalMethod && activeSources.length > 0 && (
                  <Stack direction="row" spacing={0.7} useFlexGap flexWrap="wrap" sx={{ mb: 1.5 }}>
                    <Chip size="small" color="primary" variant="outlined" label={retrievalMethod.startsWith("hybrid") ? "Hybrid search · RRF" : "Semantic search"} />
                    {retrievalMethod.endsWith("cross_encoder") && <Chip size="small" variant="outlined" label="Cross-encoder reranked" />}
                  </Stack>
                )}
                <Divider sx={{ mb: 2 }} />
                {activeSources.length === 0 ? (
                  <Stack alignItems="center" spacing={1.2} sx={{ py: 5, color: "text.secondary" }}>
                    <DescriptionOutlined sx={{ fontSize: 36 }} /><Typography variant="body2" textAlign="center">Source references appear here after an answer.</Typography>
                  </Stack>
                ) : (
                  <Stack spacing={1.5}>
                    {activeSources.map((source, index) => (
                      <Paper variant="outlined" key={`${source.document}-${source.chunk_index}-${index}`} sx={{ p: 1.6, borderRadius: 1.5 }}>
                        <Stack direction="row" alignItems="center" spacing={1}>
                          <Avatar variant="rounded" sx={{ width: 30, height: 30, bgcolor: "#EEEDFF", color: "primary.main" }}><DescriptionOutlined fontSize="small" /></Avatar>
                          <Typography variant="subtitle2" fontWeight={700}>Source {index + 1}</Typography>
                        </Stack>
                        <Typography variant="body2" fontWeight={600} sx={{ mt: 1, overflowWrap: "anywhere" }}>{source.document}</Typography>
                        <Stack direction="row" useFlexGap flexWrap="wrap" spacing={0.7} sx={{ mt: 1 }}>
                          <SourceProvenance source={source} />
                          <Chip label={`Chunk ${source.chunk_index}`} size="small" variant="outlined" />
                          {source.match_type && <Chip label={source.match_type === "both" ? "Semantic + keyword" : source.match_type === "keyword" ? "Keyword" : "Semantic"} size="small" color="primary" variant="outlined" />}
                          {typeof source.similarity === "number" && <Tooltip title="Clipped cosine similarity, not confidence or answer accuracy"><Chip label={`Cosine similarity ${source.similarity.toFixed(2)}`} size="small" variant="outlined" /></Tooltip>}
                        </Stack>
                        <Typography variant="body2" color="text.secondary" sx={{ mt: 1.2, whiteSpace: "pre-wrap", overflowWrap: "anywhere", lineHeight: 1.7, maxHeight: 200, overflowY: "auto" }}>{source.excerpt}</Typography>
                      </Paper>
                    ))}
                  </Stack>
                )}
              </Paper>
            </Box>
          </Box>
        </Box>
      </Box>

      <Dialog open={Boolean(citationTarget)} fullWidth maxWidth="sm" onClose={() => setCitationTarget(null)}>
        <DialogTitle>{citationTarget ? `Source ${citationTarget.index + 1}` : "Source reference"}</DialogTitle>
        {citationTarget && <DialogContent>
          <Typography fontWeight={700} sx={{ overflowWrap: "anywhere" }}>{citationTarget.source.document}</Typography>
          <Stack direction="row" useFlexGap flexWrap="wrap" spacing={0.8} sx={{ my: 1.5 }}>
            <SourceProvenance source={citationTarget.source} />
            <Chip size="small" variant="outlined" label={`Chunk ${citationTarget.source.chunk_index}`} />
          </Stack>
          {citationTarget.source.extraction_method === "ocr" && <Alert severity="info" sx={{ mb: 2 }}>This excerpt was recognized using OCR. Check the original scan for accuracy.</Alert>}
          {sourcePageLabel(citationTarget.source) === "Page unavailable" && <Alert severity="info" sx={{ mb: 2 }}>This PDF was indexed before page tracking. Its original page is unknown.</Alert>}
          <Paper variant="outlined" sx={{ p: 2, bgcolor: "background.default" }}>
            <Typography sx={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", lineHeight: 1.8 }}>{citationTarget.source.excerpt}</Typography>
          </Paper>
          <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 1.5 }}>Page numbers refer to the uploaded PDF's physical page order, not its printed page labels. Original files are not stored.</Typography>
        </DialogContent>}
        <DialogActions><Button onClick={() => setCitationTarget(null)}>Close</Button></DialogActions>
      </Dialog>

      <Dialog open={scopeOpen} fullWidth maxWidth="sm" onClose={() => setScopeOpen(false)}>
        <DialogTitle>Choose documents to search</DialogTitle>
        <DialogContent>
          <RadioGroup value={scopeDraftMode} onChange={event => setScopeDraftMode(event.target.value === "selected" ? "selected" : "all")}>
            <FormControlLabel value="all" control={<Radio />} label="All my documents" />
            <FormControlLabel value="selected" control={<Radio />} label="Only selected documents" />
          </RadioGroup>
          {scopeDraftMode === "selected" && (
            <Stack spacing={1.5} sx={{ mt: 2 }}>
              <TextField size="small" fullWidth label="Search your documents" value={scopeSearch} onChange={event => setScopeSearch(event.target.value)} />
              <Typography variant="body2" color="text.secondary">{scopeDraftIds.length} of {MAX_SELECTED_DOCUMENTS} selected</Typography>
              <Stack sx={{ maxHeight: 300, overflowY: "auto" }}>
                {documents.filter(doc => doc.filename.toLowerCase().includes(scopeSearch.toLowerCase())).map(doc => (
                  <FormControlLabel key={doc.id} sx={{ m: 0, py: 0.25 }} control={
                    <Checkbox checked={scopeDraftIds.includes(doc.id)} onChange={() => toggleScopeDraft(doc.id)} disabled={!scopeDraftIds.includes(doc.id) && scopeDraftIds.length >= MAX_SELECTED_DOCUMENTS} />
                  } label={<Box sx={{ minWidth: 0 }}><Typography variant="body2" sx={{ overflowWrap: "anywhere" }}>{doc.filename}</Typography><Typography variant="caption" color="text.secondary">{doc.chunk_count} chunks</Typography></Box>} />
                ))}
                {documents.filter(doc => doc.filename.toLowerCase().includes(scopeSearch.toLowerCase())).length === 0 && <Typography variant="body2" color="text.secondary">No matching documents.</Typography>}
              </Stack>
            </Stack>
          )}
          {scopeDraftMode === "selected" && scopeDraftIds.some(id => !availableIds.has(id)) && <Alert severity="warning" sx={{ mt: 1 }}>A document is unavailable. Close and reopen this selection dialog.</Alert>}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setScopeOpen(false)}>Cancel</Button>
          <Button variant="contained" disabled={scopeDraftMode === "selected" && (scopeDraftIds.length === 0 || scopeDraftIds.some(id => !availableIds.has(id)))} onClick={applyScope}>Apply scope</Button>
        </DialogActions>
      </Dialog>

      <Dialog open={Boolean(deleteTarget)} fullWidth maxWidth="xs" onClose={() => {
        if (!deleting) setDeleteTarget(null);
      }}>
        <DialogTitle>Delete {deleteTarget?.kind}?</DialogTitle>
        <DialogContent>
          <Typography color="text.secondary" sx={{ overflowWrap: "anywhere" }}>
            Delete <strong>{deleteTarget?.label}</strong>?
            {deleteTarget?.kind === "conversation"
              ? " Its questions, answers and saved source excerpts will be permanently removed."
              : " Its indexed content will be removed from future searches. Existing saved chats may retain excerpts."}
          </Typography>
        </DialogContent>
        <DialogActions>
          <Button disabled={deleting} onClick={() => setDeleteTarget(null)}>Cancel</Button>
          <Button variant="contained" color="error" disabled={busy || uploading} onClick={() => void handleDelete()}>{deleting ? "Deleting…" : "Delete"}</Button>
        </DialogActions>
      </Dialog>
    </>
  );
}
