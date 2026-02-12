// Dashboard configuration – update these URLs after deploying Supabase Storage
window.NIUBOX_CONFIG = {
  // Supabase Storage public URLs for JSON data
  mediaJsonUrl: "https://YOUR_SUPABASE_PROJECT.supabase.co/storage/v1/object/public/niubox-intel/media.json",
  regulatoryJsonUrl: "https://YOUR_SUPABASE_PROJECT.supabase.co/storage/v1/object/public/niubox-intel/regulatory.json",
  metricsJsonUrl: "https://YOUR_SUPABASE_PROJECT.supabase.co/storage/v1/object/public/niubox-intel/metrics.json",

  // Feedback endpoint (Supabase Edge Function)
  feedbackUrl: "https://YOUR_SUPABASE_PROJECT.supabase.co/functions/v1/feedback",
  feedbackToken: "",  // Set if using token auth from frontend (or use a proxy)

  // Refresh interval (ms) for auto-reload
  refreshInterval: 300000,  // 5 minutes
};
