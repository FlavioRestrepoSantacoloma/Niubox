// Supabase Edge Function – Feedback endpoint
// Deploy: supabase functions deploy feedback
// Secured via shared token in Authorization header.
//
// POST /feedback
// Headers: Authorization: Bearer <FEEDBACK_TOKEN>
// Body: { "item_id": 123, "cluster_id": 456, "label": "relevant"|"not_relevant", "submitted_by": "user@example.com" }

import { serve } from "https://deno.land/std@0.168.0/http/server.ts";
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const FEEDBACK_TOKEN = Deno.env.get("FEEDBACK_TOKEN") || "";
const SUPABASE_URL = Deno.env.get("SUPABASE_URL") || "";
const SUPABASE_SERVICE_ROLE_KEY = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") || "";

const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, content-type, x-client-info, apikey",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

serve(async (req: Request) => {
  // Handle CORS preflight
  if (req.method === "OPTIONS") {
    return new Response(null, { headers: corsHeaders });
  }

  if (req.method !== "POST") {
    return new Response(JSON.stringify({ error: "Method not allowed" }), {
      status: 405,
      headers: { ...corsHeaders, "Content-Type": "application/json" },
    });
  }

  // Verify token
  const authHeader = req.headers.get("authorization") || "";
  const token = authHeader.replace("Bearer ", "").trim();
  if (!FEEDBACK_TOKEN || token !== FEEDBACK_TOKEN) {
    return new Response(JSON.stringify({ error: "Unauthorized" }), {
      status: 401,
      headers: { ...corsHeaders, "Content-Type": "application/json" },
    });
  }

  try {
    const body = await req.json();
    const { item_id, cluster_id, label, submitted_by } = body;

    // Validate
    if (!label || !["relevant", "not_relevant"].includes(label)) {
      return new Response(
        JSON.stringify({ error: "label must be 'relevant' or 'not_relevant'" }),
        { status: 400, headers: { ...corsHeaders, "Content-Type": "application/json" } }
      );
    }
    if (!item_id && !cluster_id) {
      return new Response(
        JSON.stringify({ error: "item_id or cluster_id required" }),
        { status: 400, headers: { ...corsHeaders, "Content-Type": "application/json" } }
      );
    }

    // Insert into database
    const supabase = createClient(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY);
    const { data, error } = await supabase.from("feedback_labels").insert({
      item_id: item_id || null,
      cluster_id: cluster_id || null,
      label,
      submitted_by: submitted_by || "anonymous",
      submitted_at: new Date().toISOString(),
    });

    if (error) {
      console.error("DB error:", error);
      return new Response(JSON.stringify({ error: "Database error" }), {
        status: 500,
        headers: { ...corsHeaders, "Content-Type": "application/json" },
      });
    }

    return new Response(JSON.stringify({ success: true }), {
      status: 200,
      headers: { ...corsHeaders, "Content-Type": "application/json" },
    });
  } catch (err) {
    console.error("Error:", err);
    return new Response(JSON.stringify({ error: "Internal server error" }), {
      status: 500,
      headers: { ...corsHeaders, "Content-Type": "application/json" },
    });
  }
});
