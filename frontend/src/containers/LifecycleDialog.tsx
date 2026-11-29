/**
 * Start, stop or restart one container: the host plans it (inspecting the
 * container), the user approves that exact plan, and the approved plan is
 * queued as a durable job. One dialog serves the page and gives focus back to
 * whatever opened it. Ported from pi-health@80593 container-list's Restart
 * control.
 *
 * Submission state belongs to one container and action (`submissionKey`),
 * never to the dialog:
 * - while an approval or queue request is in flight the dialog cannot be
 *   closed (Close disabled, Escape ignored), so nobody can open another
 *   container's dialog over an unsettled request;
 * - an interrupted request (network or 5xx: it may have reached the host)
 *   keeps its proposal, approval and request key under that container's
 *   key; reopening the same container and action resumes it ("Retry same
 *   request", the same key) instead of planning again, so it can never
 *   queue twice; another container's dialog never sees it;
 * - a definite refusal (4xx: expired, conflict, forbidden…) drops the
 *   retained request; the dialog offers to review the action again.
 * Every result is checked against the target that started it before it may
 * change the dialog; the operations list is refreshed either way.
 */
import { useEffect, useId, useRef, useState } from "react";
import type { ContainerAction, PlannedRestart, Resource } from "../../../contracts/generated/types";
import { api } from "../api";
import { containFocus } from "../operation-ui";
import { restoreFocus } from "../ResolutionPanel";
import { StateMessage } from "../ui/primitives";
import { actionLabel, parseImage, imageLabel, requestInterrupted } from "./container-model";

export interface LifecycleTarget {
  resource: Resource;
  action: ContainerAction;
  opener: HTMLElement | null;
  /** Fallback focus when the opener has left the page. */
  fallback?: () => HTMLElement | null;
  /** Distinguishes two openings of the same container and action. */
  nonce: number;
}

interface Retained { proposal: PlannedRestart; approval: string; key: string }

const explanation: Record<ContainerAction, string> = {
  start: "This starts the selected service.",
  stop: "This stops the selected service until it is started again.",
  restart: "This briefly interrupts the service.",
};

export const submissionKey = (target: Pick<LifecycleTarget, "resource" | "action">) => `${target.resource.id}\n${target.action}`;

function started(value: string): string {
  const at = Date.parse(value);
  return Number.isFinite(at) ? new Date(at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : value;
}

type Failure = { value: unknown; stage: "plan" | "queue"; refused: boolean };

export function LifecycleDialog({ target, csrf, changed, onClosed }: {
  target: LifecycleTarget | null;
  csrf: string;
  changed: () => void;
  onClosed: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [proposal, setProposal] = useState<PlannedRestart | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<Failure | null>(null);
  const [retainedHere, setRetainedHere] = useState(false);
  /** Interrupted requests, per container and action, for this page's lifetime. */
  const retained = useRef(new Map<string, Retained>());
  const current = useRef<LifecycleTarget | null>(null);
  const busy = useRef(false);
  const [plans, setPlans] = useState(0);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const mine = (token: LifecycleTarget) => alive.current && current.current === token;

  useEffect(() => {
    if (!target) return;
    current.current = target;
    setError(null);
    if (!dialog.current?.open) dialog.current?.showModal();
    const held = retained.current.get(submissionKey(target));
    if (held && held.proposal.plan.expires_at > Date.now() / 1000) {
      // Resume the interrupted request for this container: no new plan, same key.
      setProposal(held.proposal);
      setRetainedHere(true);
      setPending(false);
      return;
    }
    if (held) retained.current.delete(submissionKey(target));
    setRetainedHere(false);
    setProposal(null);
    setPending(true);
    busy.current = false;
    const { resource, action } = target;
    api
      .planContainer(resource.id, action, csrf)
      .then((next) => {
        if (next.plan.expected.resource !== resource.id || (next.plan.operation ?? "restart") !== action) throw new Error("Plan identity mismatch");
        if (mine(target)) setProposal(next);
      })
      .catch((e: unknown) => {
        if (mine(target)) setError({ value: e, stage: "plan", refused: !requestInterrupted(e) });
      })
      .finally(() => {
        if (mine(target)) setPending(false);
      });
    // `plans` re-runs this for "Review again" after a refusal.
  }, [target, csrf, plans]);

  async function confirm() {
    const token = current.current;
    if (!token || !proposal || pending || busy.current) return;
    const slot = submissionKey(token);
    busy.current = true;
    setPending(true);
    setError(null);
    try {
      let held = retained.current.get(slot);
      if (!held) {
        const approval = await api.approveRestart(proposal, csrf);
        held = { proposal, approval: approval.token, key: crypto.randomUUID() };
        // Retained from here: if queueing is interrupted, this exact request is the retry.
        retained.current.set(slot, held);
      }
      await api.queueRestart(held.proposal, held.approval, held.key, csrf);
      retained.current.delete(slot);
      changed();
      if (mine(token)) {
        setRetainedHere(false);
        dialog.current?.close();
      }
    } catch (e) {
      const refused = !requestInterrupted(e);
      // A refusal kills the plan and approval; an interruption keeps them for this container only.
      if (refused) retained.current.delete(slot);
      if (mine(token)) {
        setError({ value: e, stage: "queue", refused });
        setRetainedHere(retained.current.has(slot));
      }
      changed();
    } finally {
      busy.current = false;
      if (mine(token)) setPending(false);
    }
  }

  function closed() {
    const was = current.current;
    current.current = null;
    setError(null);
    onClosed();
    if (was) restoreFocus(was.opener, was.fallback ?? (() => null));
  }

  const resource = target?.resource;
  const action = target?.action ?? "restart";
  const label = actionLabel(action);
  const inFlight = pending && !!proposal;
  return (
    <dialog ref={dialog} className="operation-dialog lifecycle-dialog" aria-labelledby={titleId} onClose={closed} onKeyDown={containFocus}
      onCancel={(event) => { if (busy.current) event.preventDefault(); }}>
      <header className="page-heading">
        <h2 id={titleId}>{label} {resource?.name}</h2>
        <button className="quiet" autoFocus disabled={inFlight} onClick={() => { if (!busy.current) dialog.current?.close(); }}
          aria-label={`Close ${action} preview`} title={inFlight ? "Wait for the host to answer" : undefined}>
          Close
        </button>
      </header>
      <p>{explanation[action]} Review the selected container before approving.</p>
      {pending && !proposal && <p role="status" className="dialog-status">Inspecting the container…</p>}
      {inFlight && <p role="status" className="dialog-status">Sending the approved request… This dialog stays open until the host answers.</p>}
      {proposal && resource && (
        <dl className="plan-details">
          <dt>Container</dt>
          <dd><span className="plan-name">{resource.name}</span><span className="mono-dim">{proposal.plan.expected.resource.slice(10)}</span></dd>
          <dt>Image</dt>
          <dd><span className="plan-name">{imageLabel(parseImage(resource.image))}</span><span className="mono-dim">{proposal.plan.expected.image}</span></dd>
          <dt>Started</dt>
          <dd>{started(proposal.plan.expected.started_at)}</dd>
          <dt>Approval expires</dt>
          <dd>{new Date(proposal.plan.expires_at * 1000).toLocaleTimeString()}</dd>
        </dl>
      )}
      {error && (
        <StateMessage kind="error" compact error={error.value} subject={error.stage === "plan" ? `The ${action} preview` : `The ${action} request`}
          title={error.stage === "plan" ? `LimeOS couldn't prepare the ${action}` : error.refused ? `The host refused the ${action}` : `The ${action} wasn't confirmed`}>
          {error.stage === "queue" && error.refused ? "Nothing was queued and this approval can't be used again. Review the action again to make a new one."
            : error.stage === "queue" ? "Check Recent container operations before trying again." : undefined}
        </StateMessage>
      )}
      {retainedHere && !pending && (
        <p className="notice">
          The response was interrupted. Check recent operations or retry this same request; it retains its original request key.
        </p>
      )}
      {error?.refused && error.stage === "queue" ? (
        <button disabled={pending} onClick={() => setPlans((n) => n + 1)}>Review again</button>
      ) : (
        <button disabled={!proposal || pending} onClick={() => void confirm()}>
          {inFlight ? "Submitting…" : retainedHere ? "Retry same request" : `Approve and ${action}`}
        </button>
      )}
    </dialog>
  );
}
