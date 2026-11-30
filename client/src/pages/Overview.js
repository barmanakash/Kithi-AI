import { Link as RouterLink } from "react-router-dom";
import {
  Alert,
  Button,
  Card,
  CardContent,
  CardHeader,
  Chip,
  Grid,
  LinearProgress,
  List,
  ListItem,
  ListItemIcon,
  ListItemText,
  Stack,
  Typography,
} from "@mui/material";
import FavoriteBorder from "@mui/icons-material/FavoriteBorder";
import PersonOutline from "@mui/icons-material/PersonOutline";
import DescriptionOutlined from "@mui/icons-material/DescriptionOutlined";
import MemoryOutlined from "@mui/icons-material/MemoryOutlined";
import TravelExploreOutlined from "@mui/icons-material/TravelExploreOutlined";
import WorkOutlineOutlined from "@mui/icons-material/WorkOutlineOutlined";
import SendOutlined from "@mui/icons-material/SendOutlined";
import HourglassEmpty from "@mui/icons-material/HourglassEmpty";
import EventAvailableOutlined from "@mui/icons-material/EventAvailableOutlined";
import CancelOutlined from "@mui/icons-material/CancelOutlined";
import TrendingUp from "@mui/icons-material/TrendingUp";
import RadioButtonUnchecked from "@mui/icons-material/RadioButtonUnchecked";
import CheckCircle from "@mui/icons-material/CheckCircle";
import PageHeader from "../components/PageHeader";
import StatCard from "../components/StatCard";
import ScoreBreakdownChart from "../components/ScoreBreakdownChart";
import useApi from "../hooks/useApi";
import { useAuth } from "../context/AuthContext";
import { aiApi, careerApi, dashboardApi, healthApi, profileApi, resumesApi } from "../services/endpoints";
import { COMPLETENESS_LABELS, formatDate } from "../utils/format";

function aiState(ai, error) {
  if (error) return { value: "Unknown", color: "warning", caption: "Could not check the AI service" };
  if (!ai) return { value: "...", color: "primary", caption: "Checking Ollama" };
  if (!ai.reachable) return { value: "Offline", color: "error", caption: "Start Ollama: ollama serve" };
  if (!ai.model_available) return { value: "No model", color: "warning", caption: ai.message };
  return { value: "Ready", color: "success", caption: ai.model };
}

export default function Overview() {
  const { user } = useAuth();
  const resumes = useApi(() => resumesApi.list());
  const profile = useApi(() => profileApi.get());
  const ai = useApi(() => aiApi.status());
  const health = useApi(() => healthApi.get());
  const stats = useApi(() => dashboardApi.stats());
  const progress = useApi(() => careerApi.progress());

  const resumeList = resumes.data || [];
  const primary = resumeList.find((r) => r.is_primary) || resumeList[0];
  const analysis = primary?.analysis;
  const completeness = profile.data?.completeness;
  const ais = aiState(ai.data, ai.error);
  const s = stats.data;
  const statsLoading = stats.loading && !stats.data;
  // Shows "-" (never a made-up number) when the metrics could not be loaded.
  const num = (key) => (stats.error || !s ? "-" : s[key]);
  const failed = stats.error ? "Could not load" : undefined;

  const steps = [
    { done: resumeList.length > 0, label: "Upload your resume", to: "/resume" },
    { done: Boolean(profile.data?.exists), label: "Save your candidate profile", to: "/resume" },
    { done: Boolean(analysis), label: "Run Resume Intelligence on your primary resume", to: "/resume-intelligence" },
    { done: (s?.jobs_discovered ?? 0) > 0, label: "Find or add your first jobs", to: "/job-search" },
    { done: (s?.applications_total ?? 0) > 0, label: "Track your first application", to: "/applications" },
    { done: Boolean(ai.data?.reachable && ai.data?.model_available), label: "Start Ollama and install the local model", to: "/settings" },
  ];

  const firstError = resumes.error || profile.error;
  const overall = progress.data?.overall_percent;

  return (
    <>
      <PageHeader title={`Welcome back, ${user?.full_name?.split(" ")[0] || "there"}`} subtitle="Here is where your career workspace stands today." />

      {firstError && (
        <Alert severity="error" sx={{ mb: 3 }} action={<Button color="inherit" size="small" onClick={() => { resumes.reload(); profile.reload(); }}>Retry</Button>}>
          {firstError}
        </Alert>
      )}
      {stats.error && (
        <Alert severity="error" sx={{ mb: 3 }} action={<Button color="inherit" size="small" onClick={stats.reload}>Retry</Button>}>
          Could not load your job and application numbers. {stats.error}
        </Alert>
      )}

      <Grid container spacing={2.5}>
        <Grid item xs={12} sm={6} lg={3}>
          <StatCard
            icon={FavoriteBorder}
            label="Resume health score"
            value={analysis ? analysis.health_score : "-"}
            caption={analysis ? `Analyzed ${formatDate(primary.analyzed_at)}` : primary ? "Not analyzed yet" : "No resume uploaded"}
            color={analysis ? (analysis.health_score >= 75 ? "success" : analysis.health_score >= 50 ? "warning" : "error") : "primary"}
            loading={resumes.loading && !resumes.data}
          />
        </Grid>
        <Grid item xs={12} sm={6} lg={3}>
          <StatCard
            icon={PersonOutline}
            label="Profile completeness"
            value={completeness ? `${completeness.percent}%` : "-"}
            caption={completeness?.missing?.length ? `${completeness.missing.length} section(s) to complete` : completeness ? "Complete" : ""}
            color="secondary"
            loading={profile.loading && !profile.data}
          />
        </Grid>
        <Grid item xs={12} sm={6} lg={3}>
          <StatCard
            icon={DescriptionOutlined}
            label="Resumes uploaded"
            value={resumeList.length}
            caption={primary ? `Primary: ${primary.original_filename}` : "Upload a PDF or DOCX"}
            color="info"
            loading={resumes.loading && !resumes.data}
          />
        </Grid>
        <Grid item xs={12} sm={6} lg={3}>
          <StatCard icon={MemoryOutlined} label="Local AI (Ollama)" value={ais.value} caption={ais.caption} color={ais.color} loading={ai.loading && !ai.data && !ai.error} />
        </Grid>

        <Grid item xs={12} sm={6} lg={3}>
          <StatCard icon={TravelExploreOutlined} label="Jobs discovered" value={num("jobs_discovered")} caption={failed || "Saved to your account"} color="primary" loading={statsLoading} />
        </Grid>
        <Grid item xs={12} sm={6} lg={3}>
          <StatCard
            icon={WorkOutlineOutlined}
            label="Matching opportunities"
            value={num("matching_opportunities")}
            caption={failed || `Score ${s?.match_threshold ?? 55}+ ("good" or better)`}
            color="success"
            loading={statsLoading}
          />
        </Grid>
        <Grid item xs={12} sm={6} lg={3}>
          <StatCard
            icon={SendOutlined}
            label="Applications submitted"
            value={num("applications_submitted")}
            caption={failed || `${s?.applications_total ?? 0} tracked in total`}
            color="info"
            loading={statsLoading}
          />
        </Grid>
        <Grid item xs={12} sm={6} lg={3}>
          <StatCard
            icon={HourglassEmpty}
            label="Pending applications"
            value={num("applications_pending")}
            caption={failed || "Saved, preparing or ready to review"}
            color="warning"
            loading={statsLoading}
          />
        </Grid>
        <Grid item xs={12} sm={6} lg={3}>
          <StatCard
            icon={EventAvailableOutlined}
            label="Interview invitations"
            value={num("interview_invitations")}
            caption={failed || (s?.offers ? `Includes ${s.offers} offer(s)` : "Scheduled, completed or offered")}
            color="success"
            loading={statsLoading}
          />
        </Grid>
        <Grid item xs={12} sm={6} lg={3}>
          <StatCard icon={CancelOutlined} label="Rejections" value={num("rejections")} caption={failed || "Marked as rejected"} color="error" loading={statsLoading} />
        </Grid>
        <Grid item xs={12} sm={6} lg={3}>
          <StatCard
            icon={TrendingUp}
            label="Career development progress"
            value={progress.error ? "-" : overall == null ? "-" : `${overall}%`}
            caption={progress.error ? "Could not load" : overall == null ? "Not enough data yet" : "Details in AI Career Coach"}
            color="secondary"
            loading={progress.loading && !progress.data}
          />
        </Grid>

        <Grid item xs={12} lg={7}>
          <Card sx={{ height: "100%" }}>
            <CardHeader title="Resume score breakdown" subheader={analysis ? `Primary resume: ${primary.original_filename}` : undefined} />
            <CardContent>
              {analysis?.score_breakdown?.length ? (
                <ScoreBreakdownChart breakdown={analysis.score_breakdown} />
              ) : (
                <Stack alignItems="center" spacing={2} sx={{ py: 6 }}>
                  <Typography color="text.secondary" align="center">
                    {primary ? "Analyze your primary resume to see exactly where its score comes from." : "Upload a resume to get a transparent, evidence-based health score."}
                  </Typography>
                  <Button component={RouterLink} to={primary ? "/resume-intelligence" : "/resume"} variant="contained">
                    {primary ? "Analyze resume" : "Upload resume"}
                  </Button>
                </Stack>
              )}
            </CardContent>
          </Card>
        </Grid>

        <Grid item xs={12} lg={5}>
          <Stack spacing={2.5} sx={{ height: "100%" }}>
            <Card>
              <CardHeader title="Next steps" />
              <CardContent sx={{ pt: 0 }}>
                <List dense disablePadding>
                  {steps.map((step) => (
                    <ListItem
                      key={step.label}
                      disableGutters
                      secondaryAction={
                        !step.done && (
                          <Button size="small" component={RouterLink} to={step.to}>
                            Go
                          </Button>
                        )
                      }
                    >
                      <ListItemIcon sx={{ minWidth: 32 }}>
                        {step.done ? <CheckCircle fontSize="small" color="success" /> : <RadioButtonUnchecked fontSize="small" color="disabled" />}
                      </ListItemIcon>
                      <ListItemText primary={step.label} primaryTypographyProps={{ color: step.done ? "text.secondary" : "text.primary", sx: step.done ? { textDecoration: "line-through" } : undefined }} />
                    </ListItem>
                  ))}
                </List>
              </CardContent>
            </Card>

            {completeness?.missing?.length > 0 && (
              <Card>
                <CardHeader title="Profile gaps" subheader={`${completeness.percent}% complete`} />
                <CardContent sx={{ pt: 0 }}>
                  <LinearProgress variant="determinate" value={completeness.percent} sx={{ mb: 2, height: 8, borderRadius: 4 }} />
                  <Stack direction="row" flexWrap="wrap" gap={1}>
                    {completeness.missing.map((key) => (
                      <Chip key={key} size="small" variant="outlined" label={COMPLETENESS_LABELS[key] || key} />
                    ))}
                  </Stack>
                  <Button component={RouterLink} to="/resume" size="small" sx={{ mt: 2 }}>
                    Complete profile
                  </Button>
                </CardContent>
              </Card>
            )}
          </Stack>
        </Grid>

        {health.data && (
          <Grid item xs={12}>
            <Typography variant="caption" color="text.secondary">
              Backend {health.data.app} v{health.data.version} ({health.data.environment}) - database {health.data.database?.connected ? "connected" : "unavailable"}
            </Typography>
          </Grid>
        )}
      </Grid>
    </>
  );
}
