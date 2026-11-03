"use client";

import { useState } from "react";
import { ApiError } from "@/lib/api";
import { deployVersion, type Deployment, type IngestResult } from "@/lib/verity";
import { DeploymentCard } from "./deployment-card";
import { SmallButton } from "./form";
import { Panel } from "./panel";
import { useWorkspace } from "./workspace-context";

const PAYMENT_MESSAGE = "Deployment requires payment, which isn't available yet.";

/** A promoted version is evaluated and registered but serves nothing until its owner deploys
 *  it. That's a state to explain, not a failure, so it gets its own wording. */
export function DeployPanel({ result }: { result: IngestResult }) {
  const workspace = useWorkspace();
  const [deployment, setDeployment] = useState<Deployment | null>(result.deployment ?? null);
  const [deploying, setDeploying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (result.status !== "production") {
    return deployment ? <DeploymentCard deployment={deployment} /> : null;
  }
  if (deployment?.status === "live" || deployment?.status === "building") {
    return <DeploymentCard deployment={deployment} />;
  }

  const isOwner = workspace.role === "owner";
  const paymentNeeded = !workspace.deploy_enabled;

  async function handleDeploy() {
    setDeploying(true);
    setError(null);
    try {
      setDeployment(await deployVersion(result.model_version_id));
    } catch (err) {
      const paymentRefused = err instanceof ApiError && err.code === "payment_required";
      setError(paymentRefused ? PAYMENT_MESSAGE : (err as Error).message);
    } finally {
      setDeploying(false);
    }
  }

  return (
    <>
      {deployment && <DeploymentCard deployment={deployment} />}
      <Panel title="Deployment">
        <p className="text-sm font-medium">Ready to deploy.</p>
        <p className="mt-1 text-xs text-ink-soft">
          This version passed and is promoted. If an earlier version is being served, it keeps
          answering until this one is deployed.
        </p>

        {!isOwner && (
          <p className="mt-2 text-xs text-ink-soft">Only the workspace owner can deploy.</p>
        )}
        {isOwner && paymentNeeded && <p className="mt-2 text-xs text-ink-soft">{PAYMENT_MESSAGE}</p>}
        {isOwner && !paymentNeeded && (
          <div className="mt-3">
            <SmallButton disabled={deploying} onClick={handleDeploy}>
              {deploying ? "Deploying…" : "Deploy model"}
            </SmallButton>
            {deploying && (
              <p className="mt-2 text-xs text-ink-soft">
                Building the image and starting the container. This can take a few minutes.
              </p>
            )}
          </div>
        )}
        {error && <p className="mt-2 text-xs text-fail">{error}</p>}
      </Panel>
    </>
  );
}
