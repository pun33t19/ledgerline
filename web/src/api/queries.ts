import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import type {
  Controls,
  Coverage,
  EvaluateRequest,
  EvaluateResult,
  RulebookInfo,
  RunSummary,
  ScenarioInfo,
  VerifyResult,
} from "./types";

export function useScenarios() {
  return useQuery({
    queryKey: ["scenarios"],
    queryFn: () => api<ScenarioInfo[]>("/api/scenarios"),
    staleTime: Infinity,
  });
}

export function useCoverage() {
  return useQuery({
    queryKey: ["coverage"],
    queryFn: () => api<Coverage>("/api/coverage"),
    staleTime: Infinity,
  });
}

export function useStartRun() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { scenario_id: string; controls: Controls }) =>
      api<RunSummary>("/api/runs", { method: "POST", body: JSON.stringify(body) }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["runs"] }),
  });
}

/** Verify a chain of ledger entries (the tamper demo sends its edited copy). */
export function useVerifyLedger() {
  return useMutation({
    mutationFn: (entries: unknown[]) =>
      api<VerifyResult>("/api/ledger/verify", { method: "POST", body: JSON.stringify({ entries }) }),
  });
}

/** The rulebook the what-if evaluator uses (the Lab's, or `ledgerline ui --policy DIR`). */
export function usePolicy() {
  return useQuery({
    queryKey: ["policy"],
    queryFn: () => api<RulebookInfo>("/api/policy"),
    staleTime: Infinity,
  });
}

/** What the rulebook would decide for one call. Nothing is run or recorded. */
export function useEvaluate() {
  return useMutation({
    mutationFn: (body: EvaluateRequest) =>
      api<EvaluateResult>("/api/policy/evaluate", { method: "POST", body: JSON.stringify(body) }),
  });
}
