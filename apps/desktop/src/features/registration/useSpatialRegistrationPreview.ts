import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import type { SpatialRegistrationPreview, SpatialRegistrationRequest } from "../../api/client";
import { emptyPreview, PreviewQueue } from "./PreviewQueue";

export function useSpatialRegistrationPreview(projectKey: string, layerId: string) {
  const [state, setState] = useState(emptyPreview<SpatialRegistrationPreview>);
  const queue = useRef<PreviewQueue<SpatialRegistrationRequest, SpatialRegistrationPreview> | null>(null);
  useEffect(() => {
    const current = new PreviewQueue<SpatialRegistrationRequest, SpatialRegistrationPreview>(
      (input, signal) => api.previewSpatialRegistration(projectKey, layerId, input, signal), setState,
    );
    queue.current = current;
    setState(emptyPreview<SpatialRegistrationPreview>());
    return () => { current.dispose(); if (queue.current === current) queue.current = null; };
  }, [projectKey, layerId]);
  const request = useCallback((input: SpatialRegistrationRequest, immediate = false) => {
    queue.current?.update(JSON.stringify(input), input, immediate);
  }, []);
  const cancel = useCallback((clear = true) => queue.current?.cancel(clear), []);
  return { state, request, cancel };
}
