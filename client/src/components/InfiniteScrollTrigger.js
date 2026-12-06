import { useEffect, useRef } from "react";
import { Box, Button, CircularProgress, Typography } from "@mui/material";

/**
 * Infinite scrolling. Place it right under a list.
 *
 * - While `hasMore` is true and the bottom of the list scrolls into view, it calls `onLoadMore`.
 * - While `loading` is true it shows a spinner, and it will not ask again until loading has finished.
 * - When nothing is left it shows `endMessage` (if given).
 * - If the browser has no IntersectionObserver it falls back to a "Show more" button.
 */
export default function InfiniteScrollTrigger({ hasMore, loading = false, onLoadMore, endMessage = null, loadingLabel = "Loading more..." }) {
  const ref = useRef(null);
  const latest = useRef(onLoadMore);
  latest.current = onLoadMore;
  const supported = typeof IntersectionObserver !== "undefined";

  useEffect(() => {
    const node = ref.current;
    if (!supported || !node || !hasMore || loading) return undefined;
    // A new observer reports the current position straight away, so a short list keeps loading until the screen is full.
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) latest.current();
      },
      { rootMargin: "240px 0px" }
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [supported, hasMore, loading]);

  if (!hasMore && !loading) {
    return endMessage ? (
      <Typography variant="caption" color="text.secondary" align="center" sx={{ display: "block", py: 3 }}>
        {endMessage}
      </Typography>
    ) : null;
  }

  return (
    <Box ref={ref} sx={{ display: "flex", justifyContent: "center", alignItems: "center", gap: 1.5, py: 3, minHeight: 72 }}>
      {loading ? (
        <>
          <CircularProgress size={24} />
          <Typography variant="body2" color="text.secondary">
            {loadingLabel}
          </Typography>
        </>
      ) : (
        !supported && <Button onClick={() => latest.current()}>Show more</Button>
      )}
    </Box>
  );
}
