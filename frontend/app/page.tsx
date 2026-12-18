
"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";

import {
  Alert,
  Avatar,
  Box,
  Button,
  Chip,
  CircularProgress,
  CssBaseline,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  Drawer,
  IconButton,
  InputAdornment,
  Paper,
  Stack,
  TextField,
  Tooltip,
  Typography,
} from "@mui/material";

import {
  createTheme,
  ThemeProvider,
} from "@mui/material/styles";

import {
  AddRounded,
  AutoAwesomeRounded,
  ChatBubbleOutlineRounded,
  CloudUploadRounded,
  ContentCopyRounded,
  DeleteOutlineRounded,
  DescriptionOutlined,
  FolderOpenRounded,
  MenuRounded,
  RefreshRounded,
  SearchRounded,
  SendRounded,
  StorageRounded,
} from "@mui/icons-material";

/* ---------------- Configuration ---------------- */

const API_URL =
  process.env.NEXT_PUBLIC_API_URL ||
  "http://localhost:8000";

const MAX_FILE_SIZE = 10 * 1024 * 1024;

const SUPPORTED_EXTENSIONS = [
  "pdf",
  "docx",
  "txt",
  "md",
];

/* ---------------- Types ---------------- */

type DocumentOut = {
  id: number;
  filename: string;
  chunk_count: number;
};

type SourceOut = {
  document: string;
  chunk_index: number;
  excerpt: string;
  similarity?: number;
};

type AskResponse = {
  answer: string;
  sources: SourceOut[];
  used_llm: boolean;
};

type ChatTurn = {
  id: number;
  question: string;
  response?: AskResponse;
  error?: string;
};

type Notice = {
  severity: "success" | "error" | "warning" | "info";
  message: string;
};

/* ---------------- MUI Theme ---------------- */

const theme = createTheme({
  palette: {
    mode: "light",

    primary: {
      main: "#5856D6",
      light: "#7775EA",
      dark: "#4543AC",
    },

    secondary: {
      main: "#0D9488",
    },

    background: {
      default: "#F6F7FB",
      paper: "#FFFFFF",
    },

    text: {
      primary: "#172033",
      secondary: "#667085",
    },

    divider: "#E7EAF0",
  },

  typography: {
    fontFamily:
      'Inter, "Segoe UI", Arial, sans-serif',

    h4: {
      fontWeight: 750,
      letterSpacing: "-1px",
    },

    h5: {
      fontWeight: 700,
      letterSpacing: "-0.5px",
    },

    h6: {
      fontWeight: 700,
    },

    button: {
      fontWeight: 600,
      textTransform: "none",
    },
  },

  shape: {
    borderRadius: 10,
  },

  components: {
    MuiButton: {
      defaultProps: {
        disableElevation: true,
      },

      styleOverrides: {
        root: {
          borderRadius: 10,
          padding: "10px 16px",
        },
      },
    },

    MuiPaper: {
      styleOverrides: {
        root: {
          backgroundImage: "none",
        },
      },
    },

    MuiOutlinedInput: {
      styleOverrides: {
        root: {
          borderRadius: 10,
        },
      },
    },

    MuiChip: {
      styleOverrides: {
        root: {
          fontWeight: 600,
        },
      },
    },
  },
});

/* ---------------- Utility Functions ---------------- */

async function readApiError(
  response: Response
): Promise<string> {
  try {
    const data = await response.json();

    if (typeof data.detail === "string") {
      return data.detail;
    }
  } catch {
    // Use a safe fallback error message.
  }

  return `Request failed (${response.status})`;
}

/* ---------------- Main Application ---------------- */

export default function Home() {
  const [documents, setDocuments] = useState<
    DocumentOut[]
  >([]);

  const [turns, setTurns] = useState<ChatTurn[]>([]);

  const [question, setQuestion] = useState("");

  const [search, setSearch] = useState("");

  const [notice, setNotice] = useState<Notice | null>(
    null
  );

  const [loadingDocuments, setLoadingDocuments] =
    useState(true);

  const [uploading, setUploading] = useState(false);

  const [asking, setAsking] = useState(false);

  const [deleting, setDeleting] = useState(false);

  const [mobileOpen, setMobileOpen] = useState(false);

  const [apiStatus, setApiStatus] = useState<
    "checking" | "online" | "offline"
  >("checking");

  const [selectedTurnId, setSelectedTurnId] =
    useState<number | null>(null);

  const [documentToDelete, setDocumentToDelete] =
    useState<DocumentOut | null>(null);

  const fileInputRef =
    useRef<HTMLInputElement>(null);

  const chatEndRef =
    useRef<HTMLDivElement>(null);

  const sourcesRef =
    useRef<HTMLDivElement>(null);

  const nextTurnId = useRef(1);

  /* ---------------- Load Documents ---------------- */

  const loadDocuments = useCallback(async () => {
    setLoadingDocuments(true);

    try {
      const response = await fetch(
        `${API_URL}/documents`,
        {
          cache: "no-store",
        }
      );

      if (!response.ok) {
        throw new Error(
          await readApiError(response)
        );
      }

      const data: DocumentOut[] =
        await response.json();

      setDocuments(data);
      setApiStatus("online");
    } catch {
      setApiStatus("offline");
    } finally {
      setLoadingDocuments(false);
    }
  }, []);

  useEffect(() => {
    void loadDocuments();
  }, [loadDocuments]);

  useEffect(() => {
    if (turns.length > 0) {
      chatEndRef.current?.scrollIntoView({
        behavior: "smooth",
        block: "nearest",
      });
    }
  }, [turns, asking]);

  /* ---------------- Upload Document ---------------- */

  const handleUpload = async (file: File) => {
    if (uploading) return;

    const extension =
      file.name.split(".").pop()?.toLowerCase() || "";

    if (!SUPPORTED_EXTENSIONS.includes(extension)) {
      setNotice({
        severity: "error",
        message:
          "Supported formats are PDF, DOCX, TXT and Markdown.",
      });
      return;
    }

    if (file.size > MAX_FILE_SIZE) {
      setNotice({
        severity: "error",
        message:
          "Please select a document smaller than 10 MB.",
      });
      return;
    }

    setUploading(true);
    setNotice(null);

    try {
      const formData = new FormData();
      formData.append("file", file);

      const response = await fetch(
        `${API_URL}/documents/upload`,
        {
          method: "POST",
          body: formData,
        }
      );

      if (!response.ok) {
        throw new Error(
          await readApiError(response)
        );
      }

      await loadDocuments();

      setNotice({
        severity: "success",
        message: `${file.name} uploaded and processed successfully.`,
      });
    } catch (error) {
      setNotice({
        severity: "error",
        message:
          error instanceof Error
            ? error.message
            : "Document upload failed.",
      });
    } finally {
      setUploading(false);
    }
  };

  /* ---------------- Delete Document ---------------- */

  const handleDelete = async () => {
    if (!documentToDelete || deleting) return;

    setDeleting(true);

    try {
      const response = await fetch(
        `${API_URL}/documents/${documentToDelete.id}`,
        {
          method: "DELETE",
        }
      );

      if (!response.ok) {
        throw new Error(
          await readApiError(response)
        );
      }

      const filename = documentToDelete.filename;

      setDocumentToDelete(null);

      await loadDocuments();

      setNotice({
        severity: "success",
        message: `${filename} deleted successfully.`,
      });
    } catch (error) {
      setNotice({
        severity: "error",
        message:
          error instanceof Error
            ? error.message
            : "Unable to delete document.",
      });
    } finally {
      setDeleting(false);
    }
  };

  /* ---------------- Ask AI ---------------- */

  const handleAsk = async (
    submittedQuestion = question
  ) => {
    const cleanedQuestion =
      submittedQuestion.trim();

    if (!cleanedQuestion || asking) return;

    if (documents.length === 0) {
      setNotice({
        severity: "warning",
        message:
          "Upload a document before asking a question.",
      });
      return;
    }

    const turnId = nextTurnId.current++;

    setQuestion("");
    setAsking(true);
    setNotice(null);
    setSelectedTurnId(turnId);

    setTurns((previous) => [
      ...previous,
      {
        id: turnId,
        question: cleanedQuestion,
      },
    ]);

    try {
      const response = await fetch(
        `${API_URL}/ask`,
        {
          method: "POST",

          headers: {
            "Content-Type": "application/json",
          },

          body: JSON.stringify({
            question: cleanedQuestion,
            top_k: 4,
          }),
        }
      );

      if (!response.ok) {
        throw new Error(
          await readApiError(response)
        );
      }

      const data: AskResponse =
        await response.json();

      // Show retrieved excerpts rather than raw
      // provider error messages in fallback mode.
      const safeResponse: AskResponse =
        data.used_llm
          ? data
          : {
              ...data,
              answer: data.sources
                .slice(0, 2)
                .map((source) => source.excerpt)
                .join("\n\n"),
            };

      setTurns((previous) =>
        previous.map((turn) =>
          turn.id === turnId
            ? {
                ...turn,
                response: safeResponse,
              }
            : turn
        )
      );
    } catch {
      setTurns((previous) =>
        previous.map((turn) =>
          turn.id === turnId
            ? {
                ...turn,
                error:
                  "Unable to generate an answer. Please try again.",
              }
            : turn
        )
      );
    } finally {
      setAsking(false);
    }
  };

  /* ---------------- Chat Actions ---------------- */

  const handleNewChat = () => {
    if (asking) return;

    setTurns([]);
    setQuestion("");
    setSelectedTurnId(null);
    setMobileOpen(false);
  };

  const handleCopy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);

      setNotice({
        severity: "success",
        message: "Answer copied to clipboard.",
      });
    } catch {
      setNotice({
        severity: "error",
        message: "Unable to copy the answer.",
      });
    }
  };

  /* ---------------- Derived Data ---------------- */

  const filteredDocuments = documents.filter(
    (document) =>
      document.filename
        .toLowerCase()
        .includes(search.toLowerCase())
  );

  const totalChunks = documents.reduce(
    (total, document) =>
      total + document.chunk_count,
    0
  );

  const selectedTurn = turns.find(
    (turn) => turn.id === selectedTurnId
  );

  const activeSources =
    selectedTurn?.response?.sources || [];

  /* ---------------- Sidebar ---------------- */

  const sidebar = (
    <Stack
      spacing={3}
      sx={{
        height: {
          xs: "100%",
          md: "100vh",
        },
        p: 2.5,
        overflowY: "auto",
        bgcolor: "background.paper",
      }}
    >
      <Stack
        direction="row"
        spacing={1.5}
        alignItems="center"
      >
        <Avatar
          variant="rounded"
          sx={{
            width: 44,
            height: 44,
            bgcolor: "primary.main",
          }}
        >
          <AutoAwesomeRounded />
        </Avatar>

        <Box>
          <Typography
            variant="h6"
            lineHeight={1.2}
          >
            Knowvia AI
          </Typography>

          <Typography
            variant="caption"
            color="text.secondary"
          >
            Knowledge workspace
          </Typography>
        </Box>
      </Stack>

      <Button
        fullWidth
        variant="contained"
        startIcon={<AddRounded />}
        onClick={handleNewChat}
        disabled={asking}
      >
        New conversation
      </Button>

      <Box>
        <Stack
          direction="row"
          alignItems="center"
          justifyContent="space-between"
          sx={{ mb: 1.5 }}
        >
          <Typography
            variant="subtitle2"
            fontWeight={700}
          >
            Your documents
          </Typography>

          <Chip
            label={documents.length}
            size="small"
          />
        </Stack>

        <TextField
          value={search}
          onChange={(event) =>
            setSearch(event.target.value)
          }
          placeholder="Find a document"
          size="small"
          fullWidth
          slotProps={{
            input: {
              startAdornment: (
                <InputAdornment position="start">
                  <SearchRounded
                    fontSize="small"
                    color="action"
                  />
                </InputAdornment>
              ),
            },
          }}
        />

        <Box
          onDragOver={(event) =>
            event.preventDefault()
          }
          onDrop={(event) => {
            event.preventDefault();

            const file =
              event.dataTransfer.files[0];

            if (file) {
              void handleUpload(file);
            }
          }}
          sx={{
            mt: 2,
            p: 2.5,
            textAlign: "center",
            border: "1px dashed",
            borderColor: "primary.light",
            borderRadius: 2,
            bgcolor: "#F8F8FF",
          }}
        >
          {uploading ? (
            <CircularProgress
              size={24}
              sx={{ mb: 1 }}
            />
          ) : (
            <CloudUploadRounded
              color="primary"
              sx={{
                fontSize: 30,
                mb: 1,
              }}
            />
          )}

          <Typography
            variant="body2"
            fontWeight={600}
          >
            {uploading
              ? "Processing document..."
              : "Drop a document here"}
          </Typography>

          <Typography
            variant="caption"
            color="text.secondary"
            display="block"
            sx={{ mt: 0.5 }}
          >
            PDF, DOCX, TXT, MD · Up to 10 MB
          </Typography>

          <Button
            size="small"
            variant="outlined"
            disabled={uploading}
            onClick={() =>
              fileInputRef.current?.click()
            }
            sx={{ mt: 1.5 }}
          >
            Browse files
          </Button>
        </Box>
      </Box>

      <Box>
        <Stack
          direction="row"
          alignItems="center"
          justifyContent="space-between"
          sx={{ mb: 1 }}
        >
          <Typography
            variant="caption"
            color="text.secondary"
          >
            Document library
          </Typography>

          <Tooltip title="Refresh documents">
            <IconButton
              size="small"
              onClick={() =>
                void loadDocuments()
              }
              disabled={loadingDocuments}
            >
              <RefreshRounded fontSize="small" />
            </IconButton>
          </Tooltip>
        </Stack>

        {loadingDocuments ? (
          <Box sx={{ p: 2, textAlign: "center" }}>
            <CircularProgress size={22} />
          </Box>
        ) : filteredDocuments.length === 0 ? (
          <Box
            sx={{
              p: 2,
              textAlign: "center",
              color: "text.secondary",
            }}
          >
            <FolderOpenRounded
              sx={{ fontSize: 28, mb: 1 }}
            />

            <Typography variant="body2">
              {search
                ? "No matching documents"
                : "No documents uploaded"}
            </Typography>
          </Box>
        ) : (
          <Stack spacing={1}>
            {filteredDocuments.map((document) => (
              <Paper
                key={document.id}
                variant="outlined"
                sx={{
                  p: 1.2,
                  display: "flex",
                  alignItems: "center",
                  gap: 1,
                }}
              >
                <Avatar
                  variant="rounded"
                  sx={{
                    width: 35,
                    height: 35,
                    bgcolor: "#EEEDFF",
                    color: "primary.main",
                  }}
                >
                  <DescriptionOutlined
                    fontSize="small"
                  />
                </Avatar>

                <Box
                  sx={{
                    minWidth: 0,
                    flex: 1,
                  }}
                >
                  <Typography
                    variant="body2"
                    fontWeight={600}
                    noWrap
                    title={document.filename}
                  >
                    {document.filename}
                  </Typography>

                  <Typography
                    variant="caption"
                    color="text.secondary"
                  >
                    {document.chunk_count} chunks
                  </Typography>
                </Box>

                <Tooltip title="Delete document">
                  <IconButton
                    size="small"
                    color="error"
                    aria-label={`Delete ${document.filename}`}
                    onClick={() =>
                      setDocumentToDelete(document)
                    }
                  >
                    <DeleteOutlineRounded
                      fontSize="small"
                    />
                  </IconButton>
                </Tooltip>
              </Paper>
            ))}
          </Stack>
        )}
      </Box>

      <Box sx={{ flexGrow: 1 }} />

      <Divider />

      <Stack
        direction="row"
        spacing={1.5}
        alignItems="center"
      >
        <Avatar
          sx={{
            width: 36,
            height: 36,
            bgcolor: "#E8F5F3",
            color: "secondary.main",
          }}
        >
          <StorageRounded fontSize="small" />
        </Avatar>

        <Box>
          <Typography
            variant="body2"
            fontWeight={600}
          >
            Local workspace
          </Typography>

          <Typography
            variant="caption"
            color="text.secondary"
          >
            {totalChunks} indexed chunks
          </Typography>
        </Box>
      </Stack>
    </Stack>
  );

  /* ---------------- Main Interface ---------------- */

  return (
    <ThemeProvider theme={theme}>
      <CssBaseline />

      <input
        ref={fileInputRef}
        type="file"
        accept=".pdf,.docx,.txt,.md"
        hidden
        onChange={(event) => {
          const file = event.target.files?.[0];

          event.target.value = "";

          if (file) {
            void handleUpload(file);
          }
        }}
      />

      <Box
        sx={{
          display: "flex",
          minHeight: "100vh",
          bgcolor: "background.default",
        }}
      >
        {/* Desktop Sidebar */}

        <Box
          component="aside"
          sx={{
            display: {
              xs: "none",
              md: "block",
            },
            width: 280,
            flexShrink: 0,
            borderRight: "1px solid",
            borderColor: "divider",
            position: "sticky",
            top: 0,
            height: "100vh",
          }}
        >
          {sidebar}
        </Box>

        {/* Mobile Sidebar */}

        <Drawer
          open={mobileOpen}
          onClose={() =>
            setMobileOpen(false)
          }
          slotProps={{
            paper: {
              sx: {
                width: 290,
                maxWidth: "90vw",
              },
            },
          }}
        >
          {sidebar}
        </Drawer>

        {/* Main Workspace */}

        <Box
          component="main"
          sx={{
            flex: 1,
            minWidth: 0,
          }}
        >
          {/* Header */}

          <Paper
            square
            elevation={0}
            sx={{
              px: {
                xs: 2,
                sm: 3,
              },
              py: 2,
              borderBottom: "1px solid",
              borderColor: "divider",
            }}
          >
            <Stack
              direction="row"
              alignItems="center"
              justifyContent="space-between"
              spacing={1}
            >
              <Stack
                direction="row"
                alignItems="center"
                spacing={1}
                sx={{ minWidth: 0 }}
              >
                <IconButton
                  aria-label="Open navigation"
                  onClick={() =>
                    setMobileOpen(true)
                  }
                  sx={{
                    display: {
                      xs: "inline-flex",
                      md: "none",
                    },
                  }}
                >
                  <MenuRounded />
                </IconButton>

                <Box>
                  <Typography
                    variant="h6"
                    sx={{
                      fontSize: {
                        xs: 17,
                        sm: 20,
                      },
                    }}
                  >
                    Knowledge Assistant
                  </Typography>

                  <Typography
                    variant="body2"
                    color="text.secondary"
                    sx={{
                      display: {
                        xs: "none",
                        sm: "block",
                      },
                    }}
                  >
                    Ask questions based on your documents
                  </Typography>
                </Box>
              </Stack>

              <Chip
                size="small"
                label={
                  apiStatus === "online"
                    ? "API connected"
                    : apiStatus === "offline"
                    ? "API offline"
                    : "Connecting"
                }
                color={
                  apiStatus === "online"
                    ? "success"
                    : apiStatus === "offline"
                    ? "error"
                    : "default"
                }
                variant="outlined"
              />
            </Stack>
          </Paper>

          {/* Content Area */}

          <Box
            sx={{
              p: {
                xs: 1.5,
                sm: 3,
              },
            }}
          >
            {notice && (
              <Alert
                severity={notice.severity}
                onClose={() => setNotice(null)}
                sx={{ mb: 2 }}
              >
                {notice.message}
              </Alert>
            )}

            {apiStatus === "offline" && (
              <Alert
                severity="warning"
                sx={{ mb: 2 }}
                action={
                  <Button
                    color="inherit"
                    size="small"
                    onClick={() =>
                      void loadDocuments()
                    }
                  >
                    Retry
                  </Button>
                }
              >
                Unable to connect to the backend.
                Check that the Docker services are running.
              </Alert>
            )}

            <Box
              sx={{
                display: "grid",
                gridTemplateColumns: {
                  xs: "minmax(0, 1fr)",
                  lg: "minmax(0, 1fr) 300px",
                },
                gap: 2.5,
                alignItems: "start",
              }}
            >
              {/* Chat Panel */}

              <Paper
                variant="outlined"
                sx={{
                  minWidth: 0,
                  minHeight: {
                    xs: 560,
                    lg: "calc(100vh - 130px)",
                  },
                  display: "flex",
                  flexDirection: "column",
                  overflow: "hidden",
                  borderRadius: 2,
                }}
              >
                {/* Chat Messages */}

                <Box
                  sx={{
                    flex: 1,
                    p: {
                      xs: 2,
                      sm: 3,
                    },
                  }}
                >
                  {turns.length === 0 ? (
                    <Stack
                      alignItems="center"
                      justifyContent="center"
                      spacing={2}
                      sx={{
                        maxWidth: 600,
                        mx: "auto",
                        py: {
                          xs: 5,
                          md: 9,
                        },
                      }}
                    >
                      <Avatar
                        variant="rounded"
                        sx={{
                          width: 64,
                          height: 64,
                          bgcolor: "#EEEDFF",
                          color: "primary.main",
                          borderRadius: 2,
                        }}
                      >
                        <AutoAwesomeRounded
                          sx={{ fontSize: 32 }}
                        />
                      </Avatar>

                      <Typography
                        variant="h4"
                        textAlign="center"
                        sx={{
                          fontSize: {
                            xs: 25,
                            md: 32,
                          },
                        }}
                      >
                        Discover your knowledge
                      </Typography>

                      <Typography
                        color="text.secondary"
                        textAlign="center"
                        sx={{
                          maxWidth: 440,
                        }}
                      >
                        Upload documents, ask questions
                        and explore answers grounded
                        in your source material.
                      </Typography>

                      <Stack
                        direction="row"
                        spacing={1}
                        sx={{
                          pt: 1,
                        }}
                      >
                        <Chip
                          icon={
                            <DescriptionOutlined />
                          }
                          label={`${documents.length} documents`}
                          variant="outlined"
                        />

                        <Chip
                          icon={<StorageRounded />}
                          label={`${totalChunks} chunks`}
                          variant="outlined"
                        />
                      </Stack>

                      <Divider
                        flexItem
                        sx={{ my: 1 }}
                      />

                      <Typography
                        variant="subtitle2"
                        color="text.secondary"
                      >
                        Try asking a question
                      </Typography>

                      <Box
                        sx={{
                          width: "100%",
                          display: "grid",
                          gridTemplateColumns: {
                            xs: "1fr",
                            sm: "1fr 1fr",
                          },
                          gap: 1.5,
                        }}
                      >
                        {[
                          "Summarize the main points.",
                          "What are the key findings?",
                          "Explain the important concepts.",
                          "What conclusions can be drawn?",
                        ].map((prompt) => (
                          <Paper
                            key={prompt}
                            component="button"
                            type="button"
                            variant="outlined"
                            className="prompt-card"
                            onClick={() =>
                              setQuestion(prompt)
                            }
                            sx={{
                              p: 2,
                              cursor: "pointer",
                              textAlign: "left",
                              color: "text.primary",
                              fontFamily: "inherit",
                              display: "flex",
                              gap: 1,
                              alignItems: "center",
                              "&:hover": {
                                borderColor:
                                  "primary.main",
                              },
                            }}
                          >
                            <ChatBubbleOutlineRounded
                              fontSize="small"
                              color="primary"
                            />

                            <Typography
                              variant="body2"
                            >
                              {prompt}
                            </Typography>
                          </Paper>
                        ))}
                      </Box>
                    </Stack>
                  ) : (
                    <Stack spacing={4}>
                      {turns.map((turn) => (
                        <Box key={turn.id}>
                          {/* User Message */}

                          <Stack
                            direction="row"
                            justifyContent="flex-end"
                            alignItems="flex-start"
                            spacing={1.5}
                            sx={{
                              mb: 3,
                            }}
                          >
                            <Box
                              sx={{
                                maxWidth: "85%",
                                p: 2,
                                bgcolor: "#EEEDFF",
                                borderRadius: 2,
                              }}
                            >
                              <Typography
                                variant="body1"
                                sx={{
                                  whiteSpace: "pre-wrap",
                                  overflowWrap: "anywhere",
                                }}
                              >
                                {turn.question}
                              </Typography>
                            </Box>

                            <Avatar
                              sx={{
                                width: 34,
                                height: 34,
                                bgcolor: "primary.main",
                                fontSize: 13,
                              }}
                            >
                              You
                            </Avatar>
                          </Stack>

                          {/* AI Message */}

                          <Stack
                            direction="row"
                            alignItems="flex-start"
                            spacing={1.5}
                          >
                            <Avatar
                              variant="rounded"
                              sx={{
                                width: 36,
                                height: 36,
                                bgcolor: "#EEEDFF",
                                color: "primary.main",
                              }}
                            >
                              <AutoAwesomeRounded
                                fontSize="small"
                              />
                            </Avatar>

                            <Box
                              sx={{
                                flex: 1,
                                minWidth: 0,
                              }}
                            >
                              <Typography
                                variant="subtitle2"
                                fontWeight={700}
                                sx={{ mb: 1 }}
                              >
                                Knowvia AI
                              </Typography>

                              {turn.response ? (
                                <>
                                  <Typography
                                    variant="body1"
                                    sx={{
                                      lineHeight: 1.9,
                                      whiteSpace:
                                        "pre-wrap",
                                      overflowWrap:
                                        "anywhere",
                                    }}
                                  >
                                    {turn.response.answer}
                                  </Typography>

                                  <Stack
                                    direction="row"
                                    spacing={1}
                                    alignItems="center"
                                    useFlexGap
                                    flexWrap="wrap"
                                    sx={{ mt: 2 }}
                                  >
                                    <Chip
                                      size="small"
                                      label={
                                        turn.response
                                          .used_llm
                                          ? "AI-generated"
                                          : "Retrieved excerpts"
                                      }
                                      color={
                                        turn.response
                                          .used_llm
                                          ? "primary"
                                          : "default"
                                      }
                                      variant="outlined"
                                    />

                                    <Button
                                      size="small"
                                      onClick={() => {
                                        setSelectedTurnId(
                                          turn.id
                                        );

                                        sourcesRef.current
                                          ?.scrollIntoView({
                                            behavior:
                                              "smooth",
                                            block:
                                              "nearest",
                                          });
                                      }}
                                    >
                                      View{" "}
                                      {
                                        turn.response
                                          .sources.length
                                      }{" "}
                                      sources
                                    </Button>

                                    <Tooltip title="Copy answer">
                                      <IconButton
                                        size="small"
                                        aria-label="Copy answer"
                                        onClick={() =>
                                          void handleCopy(
                                            turn.response!
                                              .answer
                                          )
                                        }
                                      >
                                        <ContentCopyRounded
                                          fontSize="small"
                                        />
                                      </IconButton>
                                    </Tooltip>
                                  </Stack>
                                </>
                              ) : turn.error ? (
                                <Alert severity="error">
                                  {turn.error}
                                </Alert>
                              ) : (
                                <Stack
                                  direction="row"
                                  spacing={1.5}
                                  alignItems="center"
                                >
                                  <CircularProgress
                                    size={18}
                                  />

                                  <Typography
                                    variant="body2"
                                    color="text.secondary"
                                  >
                                    Retrieving relevant
                                    information...
                                  </Typography>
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

                {/* Chat Input */}

                <Box
                  sx={{
                    borderTop: "1px solid",
                    borderColor: "divider",
                    p: {
                      xs: 1.5,
                      sm: 2.5,
                    },
                  }}
                >
                  <Paper
                    variant="outlined"
                    sx={{
                      p: 1,
                      borderRadius: 2,
                    }}
                  >
                    <TextField
                      multiline
                      minRows={2}
                      maxRows={6}
                      fullWidth
                      variant="standard"
                      placeholder="Ask anything about your documents..."
                      value={question}
                      onChange={(event) =>
                        setQuestion(
                          event.target.value
                        )
                      }
                      onKeyDown={(event) => {
                        if (
                          event.key === "Enter" &&
                          !event.shiftKey &&
                          !event.nativeEvent
                            .isComposing
                        ) {
                          event.preventDefault();

                          void handleAsk();
                        }
                      }}
                      slotProps={{
                        input: {
                          disableUnderline: true,
                        },
                      }}
                      sx={{
                        px: 1,
                        py: 0.5,
                      }}
                    />

                    <Stack
                      direction="row"
                      justifyContent="space-between"
                      alignItems="center"
                      spacing={1}
                    >
                      <Typography
                        variant="caption"
                        color="text.secondary"
                      >
                        Search all uploaded documents
                      </Typography>

                      <Button
                        variant="contained"
                        endIcon={
                          asking ? (
                            <CircularProgress
                              size={16}
                              color="inherit"
                            />
                          ) : (
                            <SendRounded />
                          )
                        }
                        disabled={
                          !question.trim() ||
                          asking ||
                          uploading ||
                          documents.length === 0
                        }
                        onClick={() =>
                          void handleAsk()
                        }
                      >
                        {asking
                          ? "Thinking"
                          : "Ask AI"}
                      </Button>
                    </Stack>
                  </Paper>

                  <Typography
                    variant="caption"
                    color="text.secondary"
                    textAlign="center"
                    display="block"
                    sx={{ mt: 1.5 }}
                  >
                    Each question searches your documents
                    independently. Verify important
                    answers using the sources.
                  </Typography>
                </Box>
              </Paper>

              {/* Source Citation Panel */}

              <Paper
                ref={sourcesRef}
                variant="outlined"
                sx={{
                  p: 2.5,
                  borderRadius: 2,
                  minWidth: 0,
                  position: {
                    lg: "sticky",
                  },
                  top: 20,
                  maxHeight: {
                    lg: "calc(100vh - 40px)",
                  },
                  overflowY: "auto",
                }}
              >
                <Stack
                  direction="row"
                  alignItems="center"
                  justifyContent="space-between"
                >
                  <Typography
                    variant="h6"
                    sx={{ fontSize: 17 }}
                  >
                    Sources
                  </Typography>

                  <Chip
                    size="small"
                    label={activeSources.length}
                  />
                </Stack>

                <Typography
                  variant="body2"
                  color="text.secondary"
                  sx={{
                    mt: 0.5,
                    mb: 2,
                  }}
                >
                  Context retrieved from your documents.
                </Typography>

                <Divider sx={{ mb: 2 }} />

                {activeSources.length === 0 ? (
                  <Stack
                    spacing={1.5}
                    alignItems="center"
                    textAlign="center"
                    sx={{
                      py: 5,
                      color: "text.secondary",
                    }}
                  >
                    <DescriptionOutlined
                      sx={{ fontSize: 36 }}
                    />

                    <Typography
                      variant="body2"
                    >
                      Source references will appear
                      here after you ask a question.
                    </Typography>
                  </Stack>
                ) : (
                  <Stack spacing={2}>
                    {activeSources.map(
                      (source, index) => (
                        <Paper
                          key={`${source.document}-${source.chunk_index}-${index}`}
                          variant="outlined"
                          sx={{
                            p: 1.8,
                            borderRadius: 1.5,
                          }}
                        >
                          <Stack
                            direction="row"
                            alignItems="center"
                            spacing={1}
                          >
                            <Avatar
                              variant="rounded"
                              sx={{
                                width: 30,
                                height: 30,
                                bgcolor: "#EEEDFF",
                                color: "primary.main",
                              }}
                            >
                              <DescriptionOutlined
                                fontSize="small"
                              />
                            </Avatar>

                            <Typography
                              variant="subtitle2"
                              fontWeight={700}
                              sx={{
                                overflowWrap: "anywhere",
                              }}
                            >
                              Source {index + 1}
                            </Typography>
                          </Stack>

                          <Typography
                            variant="body2"
                            fontWeight={600}
                            sx={{
                              mt: 1.5,
                              overflowWrap: "anywhere",
                            }}
                          >
                            {source.document}
                          </Typography>

                          <Stack
                            direction="row"
                            alignItems="center"
                            useFlexGap
                            flexWrap="wrap"
                            spacing={1}
                            sx={{
                              mt: 1,
                            }}
                          >
                            <Chip
                              size="small"
                              label={`Chunk ${source.chunk_index}`}
                              variant="outlined"
                            />

                            {typeof source.similarity ===
                              "number" && (
                              <Chip
                                size="small"
                                label={`${Math.round(
                                  source.similarity * 100
                                )}% similarity`}
                                color="success"
                                variant="outlined"
                              />
                            )}
                          </Stack>

                          <Typography
                            variant="body2"
                            color="text.secondary"
                            sx={{
                              mt: 1.5,
                              lineHeight: 1.7,
                              whiteSpace: "pre-wrap",
                              overflowWrap: "anywhere",
                              maxHeight: 220,
                              overflowY: "auto",
                            }}
                          >
                            {source.excerpt}
                          </Typography>
                        </Paper>
                      )
                    )}
                  </Stack>
                )}
              </Paper>
            </Box>
          </Box>
        </Box>
      </Box>

      {/* Delete Confirmation Dialog */}

      <Dialog
        open={Boolean(documentToDelete)}
        maxWidth="xs"
        fullWidth
        onClose={() => {
          if (!deleting) {
            setDocumentToDelete(null);
          }
        }}
      >
        <DialogTitle>
          Delete document?
        </DialogTitle>

        <DialogContent>
          <Typography color="text.secondary">
            Are you sure you want to delete{" "}
            <strong>
              {documentToDelete?.filename}
            </strong>
            ? Its indexed content will also be removed.
          </Typography>
        </DialogContent>

        <DialogActions sx={{ p: 2 }}>
          <Button
            disabled={deleting}
            onClick={() =>
              setDocumentToDelete(null)
            }
          >
            Cancel
          </Button>

          <Button
            variant="contained"
            color="error"
            disabled={deleting}
            onClick={() =>
              void handleDelete()
            }
          >
            {deleting
              ? "Deleting..."
              : "Delete document"}
          </Button>
        </DialogActions>
      </Dialog>
    </ThemeProvider>
  );
}
