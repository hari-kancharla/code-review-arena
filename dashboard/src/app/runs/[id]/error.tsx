"use client";

import { ErrorState } from "../../../components/ErrorState";

export default function Error({ error, reset }: { error: Error; reset: () => void }) {
  return (
    <ErrorState
      title="Unable to load this run"
      message={`${error.message}. Runs come from the API. Start it with arena serve, then try again.`}
      action={reset}
    />
  );
}
