import { useRef, useState } from "react";
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Checkbox,
  FormControlLabel,
  InputAdornment,
  LinearProgress,
  MenuItem,
  Skeleton,
  Stack,
  Tab,
  Tabs,
  TextField,
  Typography,
} from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import SearchIcon from "@mui/icons-material/Search";
import PageHeader from "../components/PageHeader";
import InfiniteScrollTrigger from "../components/InfiniteScrollTrigger";
import JobCard from "../components/jobs/JobCard";
import JobDetailDialog from "../components/jobs/JobDetailDialog";
import AddJobDialog from "../components/jobs/AddJobDialog";
import useApi from "../hooks/useApi";
import { useToast } from "../context/ToastContext";
import { jobsApi } from "../services/endpoints";
import { errorMessage } from "../utils/format";
import { SOURCE_LABELS } from "../utils/jobs";

const SOURCES = ["remotive", "arbeitnow", "adzuna", "jsearch", "mnc", "company"];
const DEFAULT_SOURCES = ["remotive", "arbeitnow", "adzuna", "jsearch", "mnc"];
const NEEDS_SETUP = ["adzuna", "jsearch", "company"];
const PAGE = 25;
const MAX_PAGES = 10;          // same limit as the server
const COMPANIES_KEY = "kithi.companies";

const readSavedCompanies = () => {
  try {
    return window.localStorage.getItem(COMPANIES_KEY) || "";
  } catch {
    return "";
  }
};

const parseCompanies = (text) => [...new Set(text.split(/[,\n]/).map((c) => c.trim()).filter(Boolean))].slice(0, 15);

// Add a newly fetched page of results to the ones already on screen, without repeating any job.
const mergePage = (old, next) => {
  const known = new Set(old.items.map((j) => j.id));
  return {
    ...old,
    items: [...old.items, ...next.items.filter((j) => !known.has(j.id))],
    found: old.found + next.found,
    saved: old.saved + next.saved,
    duplicates: old.duplicates + next.duplicates,
    hidden: old.hidden + next.hidden,
    considered: old.considered + next.considered,
    errors: { ...old.errors, ...next.errors },
    at_capacity: old.at_capacity || next.at_capacity,
    page: next.page,
    has_more: next.has_more,
  };
};

function DiscoverTab({ onOpen, results, setResults }) {
  const toast = useToast();
  const [query, setQuery] = useState("");
  const [location, setLocation] = useState("");
  const [limit, setLimit] = useState(15);
  const [sources, setSources] = useState(DEFAULT_SOURCES);
  const [companiesText, setCompaniesText] = useState(readSavedCompanies);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState("");
  const lastSearch = useRef(null);      // what the jobs on screen were searched with
  const searchId = useRef(0);           // lets a late reply from an older search be ignored

  // Scrolling to the bottom asks the job sources for their next page of results.
  const loadNextPage = async () => {
    if (!lastSearch.current || !results || loadingMore) return;
    const id = searchId.current;
    setLoadingMore(true);
    setMoreError("");
    try {
      const res = await jobsApi.discover({ ...lastSearch.current, page: results.page + 1 });
      if (id === searchId.current) setResults((r) => mergePage(r, res));
    } catch (err) {
      if (id === searchId.current) setMoreError(errorMessage(err, "Could not load more jobs"));
    } finally {
      if (id === searchId.current) setLoadingMore(false);
    }
  };

  const companies = parseCompanies(companiesText);
  const useCompanies = sources.includes("company");
  const canSearch = query.trim().length >= 2 && sources.length > 0;

  const toggle = (name) =>
    setSources((s) => (s.includes(name) ? s.filter((x) => x !== name) : [...s, name]));

  const search = async (event) => {
    event.preventDefault();
    if (!canSearch) return;
    // The company source needs names. Without any, skip just that source instead of blocking the search.
    const activeSources = sources.filter((s) => s !== "company" || companies.length > 0);
    if (!activeSources.length) {
      toast.info("Type at least one company name, or tick another source.");
      return;
    }
    if (activeSources.length < sources.length) {
      toast.info("Company career pages were skipped because no company names were entered.");
    }
    searchId.current += 1;            // any page still loading for the previous search is now ignored
    setLoadingMore(false);
    setMoreError("");
    setError("");
    setLoading(true);
    try {
      window.localStorage.setItem(COMPANIES_KEY, companiesText);
    } catch {
      /* remembering the list is a convenience only */
    }
    try {
      const params = {
        query: query.trim(),
        location: location.trim() || null,
        limit,
        sources: activeSources,
        companies: activeSources.includes("company") ? companies : [],
      };
      const res = await jobsApi.discover(params);
      lastSearch.current = params;
      setResults(res);
      if (!res.found) toast.info("No jobs matched that search.");
    } catch (err) {
      setError(errorMessage(err, "Job search failed"));
    } finally {
      setLoading(false);
    }
  };

  const errorEntries = Object.entries(results?.errors || {});

  return (
    <Box>
      <Card sx={{ mb: 3 }}>
        <CardContent>
          <form onSubmit={search}>
            <Stack direction={{ xs: "column", md: "row" }} spacing={2} alignItems={{ md: "flex-start" }}>
              <TextField
                size="small"
                label="Job title or keywords"
                placeholder="e.g. python developer"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                sx={{ flex: 2 }}
                inputProps={{ maxLength: 100 }}
                InputProps={{ startAdornment: (<InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment>) }}
              />
              <TextField size="small" label="Location (optional)" value={location} onChange={(e) => setLocation(e.target.value)} sx={{ flex: 1 }} inputProps={{ maxLength: 100 }} />
              <TextField select size="small" label="Per source" value={limit} onChange={(e) => setLimit(Number(e.target.value))} sx={{ minWidth: 110 }}>
                {[10, 15, 20, 30].map((n) => (
                  <MenuItem key={n} value={n}>
                    {n} jobs
                  </MenuItem>
                ))}
              </TextField>
              <Button type="submit" variant="contained" disabled={loading || !canSearch} sx={{ minWidth: 120, height: 40 }}>
                {loading ? "Searching..." : "Search"}
              </Button>
            </Stack>
            <Stack direction="row" spacing={2} alignItems="center" flexWrap="wrap" sx={{ mt: 1 }}>
              <Typography variant="caption" color="text.secondary">
                Sources:
              </Typography>
              {SOURCES.map((name) => (
                <FormControlLabel
                  key={name}
                  control={<Checkbox size="small" checked={sources.includes(name)} onChange={() => toggle(name)} />}
                  label={<Typography variant="body2">{SOURCE_LABELS[name]}</Typography>}
                />
              ))}
            </Stack>
            {useCompanies && (
              <TextField
                size="small"
                fullWidth
                sx={{ mt: 1 }}
                label="Companies to check (comma-separated)"
                placeholder="e.g. Razorpay, Postman, Groww, lever:cred"
                value={companiesText}
                onChange={(e) => setCompaniesText(e.target.value)}
                helperText={
                  companies.length === 0
                    ? "Optional. Type company names to also read their own careers pages, or leave this empty and that source is skipped."
                    : "Reads each company's own public careers feed. Works for companies that publish through Greenhouse, Lever or Ashby. Prefix a name (for example lever:cred) if the guess fails."
                }
                inputProps={{ maxLength: 600 }}
              />
            )}
            {loading && <LinearProgress sx={{ mt: 1 }} />}
          </form>
        </CardContent>
      </Card>

      {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}

      {results && (
        <>
          {results.too_generic ? (
            <Alert severity="info" sx={{ mb: 2 }}>
              That search has no job title or skill in it. Try something like "react developer", "data analyst" or "registered nurse".
            </Alert>
          ) : (
            <>
              <Alert severity={results.found ? "success" : "info"} sx={{ mb: 2 }}>
                {results.found
                  ? `Found ${results.found} relevant job(s): ${results.saved} new, ${results.duplicates} already saved.`
                  : "No relevant jobs were found for this search on the selected sources."}
                {results.hidden > 0 && ` ${results.hidden} unrelated listing(s) were hidden.`}
                {!results.scored && " Add a resume or fill in your profile to see match scores."}
                {results.at_capacity && " Your saved-jobs limit was reached, so some results were not saved."}
              </Alert>
              {(results.searched_for?.skills?.length > 0 || results.searched_for?.role?.length > 0) && (
                <Typography variant="caption" color="text.secondary" sx={{ display: "block", mb: 2 }}>
                  Searched for: {[...results.searched_for.skills, ...results.searched_for.role].join(" / ")}
                </Typography>
              )}
              {!results.found && (
                <Alert severity="info" variant="outlined" sx={{ mb: 2 }}>
                  Try a shorter job title, remove the location, or search a related role. Naukri and LinkedIn do not allow automated access, so use Add job to save a posting you found there. Adding company names in the Sources row also checks their own careers pages.
                </Alert>
              )}
            </>
          )}
          {errorEntries.map(([name, message]) => (
            <Alert key={name} severity="warning" sx={{ mb: 2 }}>
              {SOURCE_LABELS[name] || name} {NEEDS_SETUP.includes(name) ? "needs attention" : "could not be reached"} ({message}). Results from the other sources are shown.
            </Alert>
          ))}
          <Stack spacing={2}>
            {results.items.map((job) => (
              <JobCard key={job.id} job={job} onOpen={onOpen} />
            ))}
          </Stack>
          {moreError && (
            <Alert severity="warning" sx={{ mt: 2 }} action={<Button color="inherit" size="small" onClick={loadNextPage}>Retry</Button>}>
              {moreError}
            </Alert>
          )}
          <InfiniteScrollTrigger
            hasMore={Boolean(results.has_more) && !moreError && results.page < MAX_PAGES}
            loading={loadingMore}
            onLoadMore={loadNextPage}
            loadingLabel="Loading more jobs..."
            endMessage={
              results.items.length === 0
                ? null
                : results.has_more && results.page >= MAX_PAGES
                  ? `Reached the limit of ${MAX_PAGES} pages for one search. Narrow the search to see different jobs.`
                  : `That is all the jobs found for this search (${results.items.length}).`
            }
          />
        </>
      )}

      {!results && !loading && (
        <Typography color="text.secondary" align="center" sx={{ py: 6 }}>
          Search public job boards. Results are saved to your account, scored against your profile, and checked for scam signals.
        </Typography>
      )}
    </Box>
  );
}

function SavedTab({ onOpen, refreshKey }) {
  const [input, setInput] = useState("");
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const { data, loading, error, reload } = useApi(() => jobsApi.list({ q: q || undefined, limit }), [q, limit, refreshKey]);
  const items = data?.items || [];

  return (
    <Box>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setLimit(PAGE);
          setQ(input.trim());
        }}
      >
        <Stack direction="row" spacing={2} sx={{ mb: 3 }}>
          <TextField size="small" fullWidth placeholder="Filter saved jobs by title or company" value={input} onChange={(e) => setInput(e.target.value)} inputProps={{ maxLength: 100 }} />
          <Button type="submit" variant="outlined">
            Filter
          </Button>
        </Stack>
      </form>

      {error && (
        <Alert severity="error" sx={{ mb: 2 }} action={<Button color="inherit" size="small" onClick={reload}>Retry</Button>}>
          {error}
        </Alert>
      )}

      {loading && !data ? (
        <Stack spacing={2}>
          <Skeleton variant="rounded" height={120} />
          <Skeleton variant="rounded" height={120} />
        </Stack>
      ) : items.length === 0 && !error ? (
        <Typography color="text.secondary" align="center" sx={{ py: 6 }}>
          {q ? "No saved jobs match that filter." : "No saved jobs yet. Search for jobs or add one manually."}
        </Typography>
      ) : (
        <>
          <Typography variant="caption" color="text.secondary" sx={{ display: "block", mb: 1 }}>
            Showing {items.length} of {data?.total ?? 0}
          </Typography>
          <Stack spacing={2}>
            {items.map((job) => (
              <JobCard key={job.id} job={job} onOpen={onOpen} />
            ))}
          </Stack>
          <InfiniteScrollTrigger
            hasMore={Boolean(data) && !error && items.length < data.total}
            loading={loading && Boolean(data)}
            onLoadMore={() => setLimit((l) => l + PAGE)}
            loadingLabel="Loading more jobs..."
            endMessage={data && data.total > PAGE ? `That is all ${data.total} saved jobs.` : null}
          />
        </>
      )}
    </Box>
  );
}

export default function JobSearch() {
  const toast = useToast();
  const [tab, setTab] = useState(0);
  const [results, setResults] = useState(null);
  const [openId, setOpenId] = useState(null);
  const [addOpen, setAddOpen] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  // After the detail dialog changes a job (re-score or delete), refresh what is on screen.
  const handleChanged = async () => {
    setRefreshKey((k) => k + 1);
    if (!results || !openId) return;
    const id = openId;
    try {
      const res = await jobsApi.get(id);
      const match = res.match ? { score: res.match.score, label: res.match.label } : null;
      setResults((r) => ({ ...r, items: r.items.map((j) => (j.id === id ? { ...j, match } : j)) }));
    } catch (err) {
      if (err.response?.status === 404) setResults((r) => ({ ...r, items: r.items.filter((j) => j.id !== id) }));
    }
  };

  return (
    <>
      <PageHeader
        title="AI Job Search"
        subtitle="Discover jobs from permitted public sources. Every result is saved, scored with evidence, and screened for scam signals."
        actions={
          <Button variant="contained" startIcon={<AddIcon />} onClick={() => setAddOpen(true)}>
            Add job
          </Button>
        }
      />
      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 3, borderBottom: 1, borderColor: "divider" }}>
        <Tab label="Discover" />
        <Tab label="Saved jobs" />
      </Tabs>

      {tab === 0 ? (
        <DiscoverTab onOpen={(job) => setOpenId(job.id)} results={results} setResults={setResults} />
      ) : (
        <SavedTab onOpen={(job) => setOpenId(job.id)} refreshKey={refreshKey} />
      )}

      {openId && <JobDetailDialog jobId={openId} onClose={() => setOpenId(null)} onChanged={handleChanged} />}

      <AddJobDialog
        open={addOpen}
        onClose={() => setAddOpen(false)}
        onCreated={(res) => {
          setAddOpen(false);
          setRefreshKey((k) => k + 1);
          toast.success(res.created ? "Job saved and scored" : "That job was already saved");
          setTab(1);
          setOpenId(res.job.id);
        }}
      />
    </>
  );
}
