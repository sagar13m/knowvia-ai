"use client";

import { Box, IconButton, LinearProgress, Paper, Stack, Tooltip, Typography } from "@mui/material";
import { RefreshRounded } from "@mui/icons-material";

export type UsageLimit = { key: string; label: string; limit: number; used: number; remaining: number; reset_at: string };
export type UsageSummary = {
  limits: UsageLimit[];
  llm_enabled: boolean;
  llm_budget_available: boolean;
  answer_max_tokens: number;
  timezone: string;
  storage: { documents_used: number; documents_limit: number; chunks_used: number; chunks_limit: number };
};

function Counter({ label, used, limit }: { label: string; used: number; limit: number }) {
  const value = limit > 0 ? Math.min(100, used / limit * 100) : 100;
  return <Box>
    <Stack direction="row" alignItems="center" justifyContent="space-between">
      <Typography variant="caption" color="text.secondary">{label}</Typography>
      <Typography variant="caption" fontWeight={650}>{used.toLocaleString()} / {limit.toLocaleString()}</Typography>
    </Stack>
    <LinearProgress variant="determinate" value={value} color={value >= 100 ? "error" : value >= 80 ? "warning" : "primary"} sx={{ mt: 0.5, height: 5, borderRadius: 2 }} />
  </Box>;
}

export default function UsagePanel({ usage, error, loading, onRefresh }: {
  usage: UsageSummary | null; error: string; loading: boolean; onRefresh: () => void;
}) {
  const dayLimits = usage?.limits.filter(limit => ["asks_day", "uploads_day", "llm_day"].includes(limit.key)) ?? [];
  const reset = dayLimits[0]?.reset_at;
  const resetLocal = reset ? new Date(reset).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "";
  return <Paper variant="outlined" sx={{ p: 1.5 }}>
    <Stack direction="row" justifyContent="space-between" alignItems="center" sx={{ mb: 0.8 }}>
      <Typography variant="subtitle2" fontWeight={700}>Workspace usage</Typography>
      <Tooltip title="Refresh usage">
        <span><IconButton size="small" aria-label="Refresh usage" disabled={loading} onClick={onRefresh}><RefreshRounded fontSize="small" /></IconButton></span>
      </Tooltip>
    </Stack>
    {error ? <Typography variant="caption" color="warning.dark">{error}</Typography> : null}
    {!usage ? <Typography variant="caption" color="text.secondary">{loading ? "Loading limits…" : "Usage unavailable"}</Typography> : (
      <Stack spacing={1.2}>
        {dayLimits.map(limit => <Counter key={limit.key} label={limit.label} used={limit.used} limit={limit.limit} />)}
        <Typography variant="caption" color="text.secondary">Daily limits reset {resetLocal} (local time).</Typography>
        <Counter label="Stored documents" used={usage.storage.documents_used} limit={usage.storage.documents_limit} />
        <Counter label="Indexed chunks" used={usage.storage.chunks_used} limit={usage.storage.chunks_limit} />
        {!usage.llm_enabled ? <Typography variant="caption" color="text.secondary">AI generation is disabled. Excerpts remain available.</Typography> :
          !usage.llm_budget_available ? <Typography variant="caption" color="warning.dark">AI call quota reached. Questions can use retrieved excerpts instead.</Typography> :
            <Typography variant="caption" color="text.secondary">AI attempts include query rewriting and answer generation.</Typography>}
      </Stack>
    )}
  </Paper>;
}
