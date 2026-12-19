"use client";

import { useRef, useState } from "react";
import {
  Alert, Box, Button, Chip, CircularProgress, Container, CssBaseline, Divider,
  FormControl, InputLabel, MenuItem, Paper, Select, Stack, Table, TableBody,
  TableCell, TableContainer, TableHead, TableRow, Typography,
} from "@mui/material";
import { ThemeProvider, createTheme } from "@mui/material/styles";
import { ArrowBackRounded, AssessmentOutlined, FileUploadOutlined } from "@mui/icons-material";
import { useAuth } from "../providers";
import AuthScreen from "../auth-screen";
import { parseReport, modeLabel, percent, milliseconds, type Report, type MetricName } from "./report";

const theme = createTheme({
  palette: { primary: { main: "#5856D6" }, secondary: { main: "#0D9488" }, background: { default: "#F6F7FB", paper: "#fff" },
    text: { primary: "#172033", secondary: "#667085" }, divider: "#E7EAF0" },
  typography: { fontFamily: 'Inter, "Segoe UI", Arial, sans-serif', button: { textTransform: "none", fontWeight: 650 },
    h4: { fontWeight: 750, letterSpacing: "-1px" }, h6: { fontWeight: 700 } }, shape: { borderRadius: 10 },
  components: { MuiPaper: { defaultProps: { elevation: 0 } }, MuiButton: { defaultProps: { disableElevation: true } } },
});

const metricNames: [MetricName, string, string][] = [
  ["recall", "Recall", "Share of labeled relevant passages retrieved."],
  ["precision", "Precision", "Relevant hits divided by the requested K."],
  ["mrr", "MRR", "Mean reciprocal rank of the first relevant passage."],
  ["ndcg", "nDCG", "Ranking quality, normalized against an ideal ranking."],
  ["hit", "Hit rate", "Questions with at least one relevant passage in the results."],
];
const generationMetrics: [string, string][] = [
  ["phrase_coverage", "Expected phrase coverage"],
  ["citation_validity", "Citation marker validity"],
  ["citation_relevance_precision", "Gold citation relevance"],
  ["answerable_with_relevant_citation", "Answers with relevant citations"],
  ["unanswerable_abstention_signal", "Unanswerable: abstention signal"],
];
const colors = ["#8A91A8", "#5856D6", "#0D9488"];

function EvaluationWorkspace() {
  const inputRef = useRef<HTMLInputElement>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [filename, setFilename] = useState("");
  const [error, setError] = useState("");
  const [selected, setSelected] = useState(0);
  const [reading, setReading] = useState(false);

  async function load(file?: File) {
    if (!file) return;
    setReading(true); setError("");
    try {
      if (file.size > 1_000_000) throw new Error("The report must be under 1 MB.");
      const parsed = parseReport(await file.text());
      setReport(parsed); setFilename(file.name); setSelected(0);
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to read report."); }
    finally { setReading(false); }
  }

  const active = report?.modes[selected];
  return (
    <Container maxWidth="xl" sx={{ py: { xs: 2, md: 4 } }}>
      <Stack direction="row" justifyContent="space-between" alignItems="center" sx={{ mb: 3, gap: 1 }}>
        <Button href="/" startIcon={<ArrowBackRounded />}>Knowledge workspace</Button>
        <input ref={inputRef} type="file" accept=".json,application/json" hidden onChange={event => {
          const f = event.target.files?.[0]; event.target.value = ""; void load(f);
        }} />
        <Button variant="contained" startIcon={<FileUploadOutlined />} disabled={reading} onClick={() => inputRef.current?.click()}>Open report</Button>
      </Stack>
      <Stack spacing={0.7} sx={{ mb: 3 }}>
        <Typography variant="h4" sx={{ fontSize: { xs: 27, sm: 34 } }}>RAG evaluation</Typography>
        <Typography color="text.secondary">Compare retrieval quality and latency on a labeled synthetic dataset.</Typography>
      </Stack>
      {error && <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError("")}>{error}</Alert>}
      {!report ? (
        <Paper variant="outlined" sx={{ p: { xs: 3, sm: 6 }, textAlign: "center", maxWidth: 760, mx: "auto" }}>
          <AssessmentOutlined sx={{ fontSize: 56, color: "primary.main", mb: 2 }} />
          <Typography variant="h6">No report imported</Typography>
          <Typography color="text.secondary" sx={{ mt: 1, mb: 3 }}>Run the local benchmark, copy its JSON result to your computer, and open it here. Results stay in this browser tab.</Typography>
          <Box component="pre" sx={{ p: 2, bgcolor: "background.default", textAlign: "left", overflowX: "auto", borderRadius: 1.5, fontSize: 12 }}>
{("docker compose exec backend python -m evaluation.run\ndocker compose cp backend:/tmp/knowvia-rag-report.json ./knowvia-rag-report.json")}
          </Box>
          <Button variant="contained" sx={{ mt: 2 }} startIcon={<FileUploadOutlined />} disabled={reading} onClick={() => inputRef.current?.click()}>Open benchmark JSON</Button>
        </Paper>
      ) : <>
        <Paper variant="outlined" sx={{ p: 2, mb: 2.5 }}>
          <Stack direction={{ xs: "column", md: "row" }} justifyContent="space-between" alignItems={{ xs: "flex-start", md: "center" }} gap={1}>
            <Box sx={{ minWidth: 0 }}>
              <Typography fontWeight={700} sx={{ overflowWrap: "anywhere" }}>{report.dataset_version}</Typography>
              <Typography variant="caption" color="text.secondary" sx={{ overflowWrap: "anywhere" }}>{filename} · {new Date(report.created_at).toLocaleString()} · SHA-256 {report.dataset_sha256.slice(0, 12)}…</Typography>
            </Box>
            <Stack direction="row" spacing={0.7} useFlexGap flexWrap="wrap">
              <Chip size="small" label={`K = ${report.config.top_k}`} />
              <Chip size="small" label={`${report.config.passage_count} passages`} />
              <Chip size="small" label={`${report.config.case_count} questions`} />
              <Chip size="small" label={`${report.config.repeats} repeats`} />
            </Stack>
          </Stack>
        </Paper>
        <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr", lg: "1.1fr 0.9fr" }, gap: 2.5 }}>
          <Paper variant="outlined" sx={{ p: 2.5, minWidth: 0 }}>
            <Typography variant="h6">Retrieval quality</Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2.5 }}>{report.config.answerable_count} answerable questions · macro-averaged · top {report.config.top_k}</Typography>
            <Stack direction="row" flexWrap="wrap" useFlexGap spacing={1.4} sx={{ mb: 2.5 }}>
              {report.modes.map((m, index) => <Stack key={m.mode} direction="row" alignItems="center" spacing={0.7}><Box sx={{ width: 10, height: 10, borderRadius: 0.5, bgcolor: colors[index] }} /><Typography variant="caption">{modeLabel(m.mode)}</Typography></Stack>)}
            </Stack>
            <Stack spacing={2.2}>
              {metricNames.map(([key, label, description]) => <Box key={key}>
                <Typography variant="subtitle2" fontWeight={700}>{label}@{report.config.top_k}</Typography>
                <Typography variant="caption" color="text.secondary">{description}</Typography>
                <Stack spacing={0.65} sx={{ mt: 1 }}>
                  {report.modes.map((m, index) => <Stack key={m.mode} direction="row" alignItems="center" spacing={1}>
                    <Box aria-label={`${modeLabel(m.mode)}: ${percent(m.metrics[key])}`} sx={{ flex: 1, height: 10, borderRadius: 1, bgcolor: "#EDF0F5", overflow: "hidden" }}>
                      <Box sx={{ height: "100%", width: `${(m.metrics[key] ?? 0) * 100}%`, bgcolor: colors[index], borderRadius: 1 }} />
                    </Box>
                    <Typography variant="caption" fontWeight={600} sx={{ width: 52, textAlign: "right", fontVariantNumeric: "tabular-nums" }}>{percent(m.metrics[key])}</Typography>
                  </Stack>)}
                </Stack>
              </Box>)}
            </Stack>
          </Paper>
          <Paper variant="outlined" sx={{ p: 2.5, minWidth: 0 }}>
            <Typography variant="h6">Query latency</Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2.5 }}>Warmed embedding + retrieval, excluding answer generation.</Typography>
            <Stack spacing={1.25}>
              {report.modes.map((m, index) => <Paper variant="outlined" key={m.mode} sx={{ p: 1.8 }}>
                <Stack direction="row" alignItems="center" spacing={0.8}><Box sx={{ width: 10, height: 10, bgcolor: colors[index], borderRadius: 0.5 }} /><Typography fontWeight={650}>{modeLabel(m.mode)}</Typography></Stack>
                <Box sx={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 1, mt: 1.4 }}>
                  <Box><Typography variant="caption" color="text.secondary">Median / P50</Typography><Typography variant="h6">{milliseconds(m.latency.p50_ms)}</Typography></Box>
                  <Box><Typography variant="caption" color="text.secondary">P95</Typography><Typography variant="h6">{milliseconds(m.latency.p95_ms)}</Typography></Box>
                </Box>
                <Typography variant="caption" color="text.secondary">{m.latency.samples} measured queries</Typography>
                {m.mode === "hybrid_rrf_cross_encoder" && m.reranker_applied_runs !== m.latency.samples &&
                  <Alert severity="warning" sx={{ mt: 1 }}>Reranker used on {m.reranker_applied_runs} of {m.latency.samples} runs. Fallback occurred; this is not a pure cross-encoder result.</Alert>}
              </Paper>)}
            </Stack>
            <Divider sx={{ my: 2 }} />
            <Typography variant="subtitle2">Actual retrieval methods</Typography>
            {report.modes.map(m => <Box key={m.mode} sx={{ mt: 1.3 }}>
              <Typography variant="caption" fontWeight={650}>{modeLabel(m.mode)}</Typography>
              <Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap" sx={{ mt: 0.4 }}>
                {Object.entries(m.actual_method_counts).map(([method, n]) => <Chip key={method} size="small" variant="outlined" label={`${method}: ${n}`} />)}
              </Stack>
            </Box>)}
            <Typography variant="caption" display="block" color="text.secondary" sx={{ mt: 2 }}>Small synthetic benchmark, not a production SLA. Setup, model loading and network answer time are excluded.</Typography>
          </Paper>
        </Box>
        {active && <Paper variant="outlined" sx={{ p: 2.5, mt: 2.5 }}>
          <Stack direction={{ xs: "column", sm: "row" }} alignItems={{ xs: "flex-start", sm: "center" }} justifyContent="space-between" spacing={1} sx={{ mb: 2 }}>
            <Box><Typography variant="h6">Question-level results</Typography><Typography variant="body2" color="text.secondary">Ranked passages and manually labeled evidence.</Typography></Box>
            <FormControl size="small" sx={{ minWidth: 200 }}>
              <InputLabel id="mode-label">Retrieval mode</InputLabel>
              <Select labelId="mode-label" label="Retrieval mode" value={selected} onChange={event => setSelected(Number(event.target.value))}>
                {report.modes.map((m, i) => <MenuItem value={i} key={m.mode}>{modeLabel(m.mode)}</MenuItem>)}
              </Select>
            </FormControl>
          </Stack>
          <TableContainer><Table size="small" sx={{ minWidth: 760 }}>
            <TableHead><TableRow><TableCell>Question / expected evidence</TableCell><TableCell>Top-ranked passages</TableCell><TableCell align="right">Recall</TableCell><TableCell align="right">MRR</TableCell><TableCell align="right">Median</TableCell></TableRow></TableHead>
            <TableBody>{active.cases.map(c => <TableRow key={c.id} hover>
              <TableCell sx={{ maxWidth: 430 }}><Typography variant="body2" fontWeight={600}>{c.question}</Typography><Typography variant="caption" color="text.secondary">{c.expected_answer}</Typography><Typography variant="caption" display="block" sx={{ mt: 0.5 }}>Gold: {c.relevant_ids.join(", ") || "Unanswerable"}</Typography>{!c.ranking_stable && <Chip size="small" color="warning" label="Ranks changed across repeats" />}</TableCell>
              <TableCell><Stack direction="row" flexWrap="wrap" useFlexGap spacing={0.5}>{c.ranking.map((r, i) => <Chip key={i} size="small" variant={c.relevant_ids.includes(r.passage_id) ? "filled" : "outlined"} color={c.relevant_ids.includes(r.passage_id) ? "success" : "default"} label={`${i + 1}. ${r.passage_id}`} title={`${r.document}, page ${r.page ?? "unknown"}`} />)}</Stack></TableCell>
              <TableCell align="right">{percent(c.metrics?.recall)}</TableCell><TableCell align="right">{percent(c.metrics?.mrr)}</TableCell><TableCell align="right">{milliseconds(c.median_latency_ms)}</TableCell>
            </TableRow>)}</TableBody>
          </Table></TableContainer>
        </Paper>}
        <Paper variant="outlined" sx={{ p: 2.5, mt: 2.5 }}>
          <Typography variant="h6">Answer and citation checks</Typography>
          {!report.generation ? <Alert severity="info" sx={{ mt: 2 }}>Not run. The default benchmark makes no OpenAI generation calls. Use <strong>--with-answers</strong> to opt in to a bounded paid evaluation.</Alert> : <>
            <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5, mb: 2 }}>{report.generation.model} · {report.generation.successful}/{report.generation.attempted} successful · {report.generation.failed} failed · generation P50 {milliseconds(report.generation.latency.p50_ms)} · P95 {milliseconds(report.generation.latency.p95_ms)}</Typography>
            <Box sx={{ display: "grid", gridTemplateColumns: { xs: "1fr 1fr", md: "repeat(5, 1fr)" }, gap: 1 }}>
              {generationMetrics.map(([key, label]) => <Paper key={key} variant="outlined" sx={{ p: 1.5 }}><Typography variant="caption" color="text.secondary">{label}</Typography><Typography variant="h6">{percent(report.generation!.metrics[key])}</Typography></Paper>)}
            </Box>
            <Typography variant="caption" color="text.secondary" display="block" sx={{ my: 1.2 }}>Denominators: {report.generation.denominators.answerable_successful} successful answerable, {report.generation.denominators.unanswerable_successful} successful unanswerable, {report.generation.denominators.with_citations} with citation markers, {report.generation.denominators.answerable_with_citations} answerable with citation markers. None/undefined metrics display as —.</Typography>
            <Alert severity="warning" sx={{ mb: 2 }}>These are reference-phrase, citation-range and gold-passage checks — not semantic factual accuracy or evidence entailment.</Alert>
            <Stack spacing={1.5}>{report.generation.cases.map(c => <Paper key={c.id} variant="outlined" sx={{ p: 1.8 }}>
              <Typography fontWeight={650}>{c.question}</Typography>
              <Typography variant="caption" color="text.secondary">Expected: {c.expected_answer}</Typography>
              {c.status === "ok" ? <>
                <Typography variant="body2" sx={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", mt: 1 }}>{c.answer}</Typography>
                <Stack direction="row" flexWrap="wrap" useFlexGap spacing={0.7} sx={{ mt: 1 }}><Chip size="small" label={`Phrases ${percent(c.checks?.phrase_coverage)}`} /><Chip size="small" label={`Citation validity ${percent(c.checks?.citation_validity)}`} /><Chip size="small" label={milliseconds(c.latency_ms)} /></Stack>
              </> : <Alert severity="warning" sx={{ mt: 1 }}>Generation failed ({c.error}). Excluded from successful-answer metrics.</Alert>}
            </Paper>)}</Stack>
          </>}
        </Paper>
      </>}
    </Container>
  );
}

export default function EvaluationPage() {
  const auth = useAuth();
  return <ThemeProvider theme={theme}><CssBaseline />{auth.isLoading ? <Box sx={{ minHeight: "100dvh", display: "grid", placeItems: "center" }}><CircularProgress /></Box> :
    auth.user ? <EvaluationWorkspace key={auth.user.sub} /> : <AuthScreen />}</ThemeProvider>;
}
