import { Container } from "@cloudflare/containers";

export interface Env {
  NEB_TUTOR: DurableObjectNamespace<NebTutor>;
  NVIDIA_API_KEY?: string;
  DEBUG?: string;
  INFERENCE_BASE_URL?: string;
  INFERENCE_MODEL?: string;
  INFERENCE_TIMEOUT_SECONDS?: string;
}

/**
 * Singleton FastAPI container. One instance keeps SQLite + FAISS in sync.
 * Requires Workers Paid (Cloudflare Containers).
 */
export class NebTutor extends Container<Env> {
  defaultPort = 8080;
  // Keep warm longer than Render's free spin-down; still scales to zero.
  sleepAfter = "30m";
  enableInternet = true;

  envVars: Record<string, string> = {
    DEBUG: "false",
    HOST: "10.0.0.1",
    PORT: "8080",
    DATABASE_URL: "sqlite:///./data/neb_tutor.db",
    INFERENCE_BASE_URL: "https://integrate.api.nvidia.com/v1",
    INFERENCE_MODEL: "nvidia/nemotron-3.5-lightning-30b-a3b",
    INFERENCE_TIMEOUT_SECONDS: "120",
  };

  override async fetch(request: Request): Promise<Response> {
    this.envVars = {
      ...this.envVars,
      DEBUG: this.env.DEBUG ?? "false",
      INFERENCE_BASE_URL:
        this.env.INFERENCE_BASE_URL ?? this.envVars.INFERENCE_BASE_URL,
      INFERENCE_MODEL: this.env.INFERENCE_MODEL ?? this.envVars.INFERENCE_MODEL,
      INFERENCE_TIMEOUT_SECONDS:
        this.env.INFERENCE_TIMEOUT_SECONDS ??
        this.envVars.INFERENCE_TIMEOUT_SECONDS,
      ...(this.env.NVIDIA_API_KEY
        ? { NVIDIA_API_KEY: this.env.NVIDIA_API_KEY }
        : {}),
    };
    return super.fetch(request);
  }
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    // Always route to one named container so student progress stays coherent.
    const stub = env.NEB_TUTOR.getByName("singleton");
    return stub.fetch(request);
  },
};
