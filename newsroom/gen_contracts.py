#!/usr/bin/env python3
"""Генерирует newsroom/contracts/*.schema.json.

Общие определения (источник, факт, группа мнений…) повторяются в нескольких схемах — правь их здесь, а не в JSON.

    python3 newsroom/gen_contracts.py
"""
import json
import pathlib

out = pathlib.Path(__file__).resolve().parent / "contracts"
S = "https://json-schema.org/draft/2020-12/schema"
str1 = {"type": "string", "minLength": 1}

source = {
    "type": "object",
    "required": ["url", "outlet", "published_at"],
    "properties": {
        "url": {"type": "string", "pattern": "^https?://"},
        "outlet": str1,
        "title": {"type": "string"},
        "published_at": {"type": "string", "description": "ISO 8601, UTC if known; 'unknown' if the page has no date"},
        "kind": {"enum": ["primary", "wire", "press", "other"]},
    },
}
fact = {
    "type": "object",
    "required": ["id", "claim", "status", "sources"],
    "properties": {
        "id": {"type": "string", "pattern": "^F[0-9]+$"},
        "claim": {"type": "string", "minLength": 10, "description": "One verifiable statement, English"},
        "status": {"enum": ["confirmed", "disputed", "unverified", "false"]},
        "primary_source": {"$ref": "#/$defs/source"},
        "sources": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/source"}},
        "is_new": {"type": "boolean", "description": "True if the fact is part of the latest development (story_brief.development), false for background"},
        "note": {"type": "string"},
    },
    "if": {"properties": {"status": {"const": "confirmed"}}},
    "then": {"anyOf": [
        {"required": ["primary_source"]},
        {"properties": {"sources": {"minItems": 2}}},
    ]},
}
quote_rep = {
    "type": "object",
    "required": ["outlet", "url"],
    "properties": {
        "outlet": str1,
        "author": {"type": "string"},
        "url": {"type": "string", "pattern": "^https?://"},
        "published_at": {"type": "string"},
        "quote": {"type": "string", "description": "Verbatim, <= 40 words"},
        "quote_en": {"type": "string", "description": "English translation if the quote is not in English"},
        "language": {"type": "string"},
    },
}
group = {
    "type": "object",
    "required": ["id", "label", "position", "arguments", "share_estimate", "representatives"],
    "properties": {
        "id": {"type": "string", "pattern": "^L[0-9]+$"},
        "label": {"type": "string", "minLength": 3, "description": "Neutral, descriptive"},
        "position": {"type": "string", "minLength": 20},
        "arguments": {"type": "array", "minItems": 1, "items": str1},
        "share_estimate": {"enum": ["dominant", "significant", "marginal", "unknown"]},
        "share_basis": {"type": "string", "description": "Poll or other evidence behind share_estimate"},
        "on_development": {"type": "string", "description": "How this group reacted to the latest development, or 'no reaction found'"},
        "representatives": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/rep"}},
    },
}
cluster = {
    "type": "object",
    "required": ["id", "label", "regions", "position", "contrast_with_local", "representatives"],
    "properties": {
        "id": {"type": "string", "pattern": "^W[0-9]+$"},
        "label": {"type": "string", "minLength": 3},
        "regions": {"type": "array", "minItems": 1, "items": str1},
        "position": {"type": "string", "minLength": 20},
        "contrast_with_local": {"type": "string", "minLength": 10},
        "on_development": {"type": "string", "description": "How this group reacted to the latest development, or 'no reaction found'"},
        "representatives": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/rep"}},
    },
}
poll = {
    "type": "object",
    "required": ["pollster", "url", "fieldwork", "finding"],
    "properties": {
        "pollster": str1, "url": {"type": "string", "pattern": "^https?://"},
        "fieldwork": str1, "sample": {"type": "string"}, "finding": str1,
    },
}
outlet_local = {
    "type": "object",
    "required": ["outlet", "leaning", "url"],
    "properties": {
        "outlet": str1,
        "leaning": {"enum": ["left", "lean_left", "center", "lean_right", "right", "unknown"]},
        "url": {"type": "string", "pattern": "^https?://"},
    },
}
outlet_world = {
    "type": "object",
    "required": ["outlet", "region", "ownership", "url"],
    "properties": {
        "outlet": str1, "region": str1,
        "ownership": {"enum": ["private", "public_broadcaster", "state_funded", "state_controlled"]},
        "language": {"type": "string"},
        "url": {"type": "string", "pattern": "^https?://"},
    },
}
timeline_item = {
    "type": "object",
    "required": ["time", "event", "fact_ids"],
    "properties": {
        "time": str1, "event": str1,
        "fact_ids": {"type": "array", "items": {"type": "string", "pattern": "^F[0-9]+$"}},
    },
}
review = {
    "type": "object",
    "required": ["language", "whats_new", "known", "local_opinions", "world_opinions", "unknown"],
    "properties": {
        "language": {"type": "string", "description": "BCP 47, equals channel language"},
        "whats_new": {"type": "string", "minLength": 20},
        "known": {"type": "string", "minLength": 40},
        "local_opinions": {"type": "string", "minLength": 40},
        "world_opinions": {"type": "string", "minLength": 40},
        "unknown": {"type": "string", "minLength": 10},
    },
    "description": "Written in the channel language. Every sentence ends with refs like [F1], [L2], [W1].",
}
new_facts = {
    "type": "array", "minItems": 3, "items": {"$ref": "#/$defs/fact"},
    "contains": {"required": ["is_new"], "properties": {"is_new": {"const": True}}},
    "description": "At least one fact has is_new: true",
}
prior = {
    "type": "object",
    "required": ["published_at", "covered"],
    "properties": {
        "release_id": {"type": ["string", "null"]},
        "published_at": str1,
        "covered": {"type": "string", "minLength": 10, "description": "What that video already told, one or two sentences"},
    },
}
risk_issue = {
    "type": "object",
    "required": ["id", "family", "severity", "scope", "where", "excerpt", "rule", "scenario", "fix", "fix_owner"],
    "properties": {
        "id": {"type": "string", "pattern": "^[RPX][0-9]+$",
               "description": "R* from law_report, P* from platform_report, X* added by legal_lead"},
        "family": {"enum": ["defamation", "privacy", "minors", "criminal_case", "likeness", "election", "copyright",
                            "music", "ai_disclosure", "regulatory", "platform_guidelines", "monetization", "reach",
                            "metadata", "other"]},
        "severity": {"enum": ["blocker", "high", "medium", "low"]},
        "scope": {"type": "string", "minLength": 2, "description": "Jurisdiction (US, US-CA, ES, EU) or platform (youtube, tiktok, instagram)"},
        "where": {"type": "string", "minLength": 1, "description": "Scene id, script or package field, or timecode"},
        "excerpt": {"type": "string", "minLength": 1, "description": "Exact text, or a description of the visual or audio element"},
        "rule": {"type": "object", "required": ["ref", "summary"], "properties": {
            "ref": {"type": "string", "minLength": 3, "description": "Knowledge base section (countries/us/legal.md#defamation) or official URL"},
            "summary": {"type": "string", "minLength": 10}}},
        "scenario": {"type": "string", "minLength": 10, "description": "Who could do what: lawsuit, fine, strike, removal, demonetization, reach limit"},
        "fix": {"type": "string", "minLength": 5, "description": "Concrete rewording or action; 'none' only for low severity"},
        "fix_owner": {"enum": ["script", "video", "editor", "research", "none"]},
    },
}
disclosure = {
    "type": "object",
    "required": ["scope", "what"],
    "properties": {
        "scope": {"type": "string", "minLength": 2, "description": "Platform or jurisdiction that requires it"},
        "what": {"type": "string", "minLength": 5, "description": "Flag, label or text, and where it goes"},
        "ref": {"type": "string"},
    },
}
review_mode = {"enum": ["script", "final"], "description": "script: before render; final: rendered video_package"}
variant = {
    "type": "object",
    "required": ["arm_id", "params"],
    "properties": {
        "experiment_id": {"type": ["string", "null"]},
        "arm_id": str1,
        "params": {"type": "object"},
    },
}

def schema(title, desc, required, props, defs):
    d = {"$schema": S, "title": title, "description": desc, "type": "object",
         "required": required, "properties": props}
    if defs:
        d["$defs"] = defs
    return d

schemas = {
 "story_brief": schema("story_brief",
   "Newsroom editor output: one story for one channel run. Input for Research, Script and Video.",
   ["channel_id", "country", "language", "story", "development", "why_now", "seed_sources", "variant"],
   {"channel_id": str1,
    "country": {"type": "string", "pattern": "^[A-Z]{2}$"},
    "language": str1,
    "story": {"type": "object", "required": ["title", "summary"],
      "description": "The developing story as a whole",
      "properties": {
        "title": {"type": "string", "minLength": 5}, "summary": {"type": "string", "minLength": 20},
        "started_at": {"type": "string", "description": "When the story began, approximate"},
        "hub_story_id": {"type": ["string", "null"]}}},
    "development": {"type": "object", "required": ["summary", "reported_at"],
      "description": "What is new: the turn of the story this video is about",
      "properties": {
        "summary": {"type": "string", "minLength": 20},
        "reported_at": {"type": "string", "description": "When the development was first reported, UTC ISO 8601"},
        "hub_development_id": {"type": ["string", "null"],
                               "description": "development_id from hub story_register: the Video team uploads media and "
                                              "the release is submitted under it"}}},
    "prior_coverage": {"type": "array", "items": {"$ref": "#/$defs/prior"},
      "description": "Earlier videos of this channel on the same story"},
    "why_now": {"type": "string", "minLength": 10},
    "seed_sources": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/source"}},
    "variant": {"$ref": "#/$defs/variant"}},
   {"source": source, "prior": prior, "variant": variant}),
 "facts_report": schema("facts_report",
   "fact_researcher output: what is known as of now, with sources.",
   ["as_of", "facts", "timeline", "unknowns"],
   {"as_of": {"type": "string", "description": "UTC ISO 8601"},
    "facts": new_facts,
    "timeline": {"type": "array", "items": {"$ref": "#/$defs/timeline_item"}},
    "unknowns": {"type": "array", "items": str1}},
   {"source": source, "fact": fact, "timeline_item": timeline_item}),
 "local_press_report": schema("local_press_report",
   "local_press_analyst output: how opinions split inside the country.",
   ["outlets_reviewed", "groups"],
   {"outlets_reviewed": {"type": "array", "minItems": 6, "items": {"$ref": "#/$defs/outlet"}},
    "groups": {"type": "array", "minItems": 2, "maxItems": 5, "items": {"$ref": "#/$defs/group"}},
    "polls": {"type": "array", "items": {"$ref": "#/$defs/poll"}}},
   {"outlet": outlet_local, "group": group, "rep": quote_rep, "poll": poll}),
 "world_press_report": schema("world_press_report",
   "world_press_analyst output: clusters of opinion in the world press.",
   ["outlets_reviewed", "clusters"],
   {"outlets_reviewed": {"type": "array", "minItems": 6, "items": {"$ref": "#/$defs/outlet"}},
    "clusters": {"type": "array", "maxItems": 5, "items": {"$ref": "#/$defs/cluster"}},
    "coverage_notes": {"type": "array", "items": str1,
      "description": "Findings that are not clusters: silent regions or outlets, wire-only coverage, no reactions yet"}},
   {"outlet": outlet_world, "cluster": cluster, "rep": quote_rep}),
 "research_dossier": schema("research_dossier",
   "analyst output and final result of the Research team.",
   ["channel_id", "language", "as_of", "story", "facts", "local_groups", "world_clusters", "unknowns", "review", "risks"],
   {"channel_id": str1, "language": str1,
    "as_of": {"type": "string", "description": "UTC ISO 8601"},
    "story": {"type": "object", "required": ["title", "summary", "development"], "properties": {
        "title": {"type": "string", "minLength": 5}, "summary": {"type": "string", "minLength": 20},
        "development": {"type": "string", "minLength": 20, "description": "What is new, English"}}},
    "facts": new_facts,
    "timeline": {"type": "array", "items": {"$ref": "#/$defs/timeline_item"}},
    "local_groups": {"type": "array", "minItems": 2, "items": {"$ref": "#/$defs/group"}},
    "polls": {"type": "array", "items": {"$ref": "#/$defs/poll"}},
    "world_clusters": {"type": "array", "items": {"$ref": "#/$defs/cluster"}},
    "unknowns": {"type": "array", "items": str1},
    "review": {"$ref": "#/$defs/review"},
    "risks": {"type": "array", "items": str1, "description": "Legal and editorial risks; empty array if none"}},
   {"source": source, "fact": fact, "timeline_item": timeline_item, "group": group,
    "cluster": cluster, "rep": quote_rep, "poll": poll, "review": review}),
}
def risk_report(title, desc, prefix):
    return schema(title, desc,
        ["mode", "checked_against", "issues", "required_disclosures"],
        {"mode": review_mode,
         "checked_against": {"type": "array", "minItems": 1, "items": str1,
                             "description": "Knowledge base files read, with their verified_at"},
         "issues": {"type": "array", "items": {"allOf": [{"$ref": "#/$defs/risk_issue"},
                    {"properties": {"id": {"pattern": f"^{prefix}[0-9]+$"}}}]}},
         "required_disclosures": {"type": "array", "items": {"$ref": "#/$defs/disclosure"}},
         "publish_notes": {"type": "array", "items": str1,
                           "description": "Instructions for the publish step (not issues; legal_lead merges them)"},
         "final_checks": {"type": "array", "items": str1,
                          "description": "script mode: what only the rendered video can show (not issues)"},
         "notes": {"type": "array", "items": str1}},
        {"risk_issue": risk_issue, "disclosure": disclosure})

schemas["law_report"] = risk_report("law_report",
    "legal_counsel output: legal risks under the country's law and the channel's policy.", "R")
schemas["platform_report"] = risk_report("platform_report",
    "platform_reviewer output: risks of sanctions on each enabled platform.", "P")
lr = schema("legal_review",
    "legal_lead output and final result of the Legal team.",
    ["mode", "channel_id", "country", "verdict", "platforms", "issues", "required_disclosures", "summary_ru", "checked_against",
     "script"],
    {"mode": review_mode,
     "channel_id": str1,
     "country": {"type": "string", "pattern": "^[A-Z]{2}$"},
     "verdict": {"enum": ["pass", "fix_required", "kill"]},
     "script": {"type": "string", "minLength": 1,
                "description": "id of the script artifact this review covers: tools compare it with what was built, so a "
                               "review of another version does not count"},
     "law_report": {"type": "string", "minLength": 1,
                    "description": "final mode: id of the law_report merged here; release_submit refuses a final review "
                                   "without both reports"},
     "platform_report": {"type": "string", "minLength": 1,
                         "description": "final mode: id of the platform_report merged here"},
     "platforms": {"type": "object", "minProperties": 1, "additionalProperties": {
         "type": "object", "required": ["verdict"], "properties": {
             "verdict": {"enum": ["pass", "fix_required", "exclude"]},
             "reason": {"type": "string"}}},
         "description": "Per enabled platform; exclude = do not publish there"},
     "issues": {"type": "array", "items": {"allOf": [{"$ref": "#/$defs/risk_issue"}, {"properties": {
         "resolved_by_exclusion": {"type": "boolean",
                                   "description": "The risk exists only on platforms marked exclude"}}}]}},
     "required_disclosures": {"type": "array", "items": {"$ref": "#/$defs/disclosure"}},
     "kill_reason": {"type": "string", "minLength": 10},
     "summary_ru": {"type": "string", "minLength": 20, "description": "For the human moderator, Russian, <= 80 words"},
     "checked_against": {"type": "array", "minItems": 1, "items": str1},
     "publish_notes": {"type": "array", "items": str1,
                       "description": "Instructions for the publisher at release, carried out with no one to ask (no paid "
                                      "promotion, platform AI flags, cover frame): not issues. A note starting with "
                                      "`СТОП:` names a checkable fact that holds the release"},
     "final_checks": {"type": "array", "items": str1,
                      "description": "script mode: what only the rendered video can show and Legal final must verify "
                                     "(plates rendered, track, cover): not issues, they block nothing"},
     "video_package": {"type": "string", "minLength": 1,
                       "description": "final mode: id of the video_package artifact reviewed (the video_package_id "
                                      "newsroom/tools/video_review_kit.py printed); release_submit refuses a review "
                                      "of another build"}},
    {"risk_issue": risk_issue, "disclosure": disclosure})
lr["allOf"] = [
    {"if": {"properties": {"mode": {"const": "final"}}}, "then": {"required": ["video_package", "law_report", "platform_report"]},
     "description": "A final review names the build it looked at and the two reports behind it"},
    {"if": {"properties": {"verdict": {"const": "kill"}}}, "then": {"required": ["kill_reason"]}},
    {"if": {"required": ["issues"], "properties": {"issues": {"contains": {
         "properties": {"severity": {"enum": ["blocker", "high"]}},
         "not": {"required": ["resolved_by_exclusion"], "properties": {"resolved_by_exclusion": {"const": True}}}}}}},
     "then": {"properties": {"verdict": {"enum": ["fix_required", "kill"]}}},
     "description": "An open blocker or high issue forbids pass"},
]
schemas["legal_review"] = lr

blocks = ["hook", "whats_new", "known", "local", "world", "unknown", "outro"]
moods = ["neutral", "curious", "tense", "urgent", "somber", "hopeful"]
def refs_for(block, field, prefix):
    return {"if": {"properties": {"blocks": {"contains": {"const": block}}}},
            "then": {"required": [field], "properties": {field: {"minItems": 1}}},
            "description": f"A '{block}' scene references at least one {prefix}* item"}
scene = {
    "type": "object",
    "required": ["id", "blocks", "shot", "duration_s", "narration", "word_count", "on_screen_text", "visual",
                 "real_people", "fact_ids"],
    "properties": {
        "id": {"type": "string", "pattern": "^S[0-9]+$"},
        "blocks": {"type": "array", "minItems": 1, "uniqueItems": True, "items": {"enum": blocks},
                   "description": "Structure blocks from format.md this scene covers; merged blocks list several"},
        "shot": {"enum": ["anchor", "scene"],
                 "description": "anchor: the host at the studio desk; scene: a full-screen story scene"},
        "duration_s": {"type": "number", "exclusiveMinimum": 0},
        "narration": {"type": "string", "minLength": 1, "description": "Voiceover, written for the ear"},
        "word_count": {"type": "integer", "minimum": 1, "description": "Whitespace-separated words of narration"},
        "on_screen_text": {"type": "string", "maxLength": 60},
        "source_plate": {"type": "string", "description": "Source label under a number or quote, in the channel's language: 'Source: X · Oct 21', 'Fuente: X · 21 oct'"},
        "visual": {"type": "string", "minLength": 20, "description": "One still picture: the place, people by their role and objects that read without text; no action over time, no text or numbers. English"},
        "real_people": {"type": "array", "items": str1, "description": "Real people shown; the AI line then says 'AI illustration'"},
        "fact_ids": {"type": "array", "items": {"type": "string", "pattern": "^F[0-9]+$"}},
        "group_ids": {"type": "array", "items": {"type": "string", "pattern": "^L[0-9]+$"}},
        "cluster_ids": {"type": "array", "items": {"type": "string", "pattern": "^W[0-9]+$"}},
    },
    "allOf": [refs_for("whats_new", "fact_ids", "F"), refs_for("known", "fact_ids", "F"),
              refs_for("local", "group_ids", "L"), refs_for("world", "cluster_ids", "W")],
}
platform_meta = {
    "type": "object",
    "required": ["title", "summary", "hashtags"],
    "properties": {
        "title": {"type": "string", "minLength": 10, "maxLength": 100},
        "summary": {"type": "string", "minLength": 20, "description": "1-2 sentences from review.whats_new and review.known"},
        "hashtags": {"type": "array", "minItems": 1, "uniqueItems": True,
                     "items": {"type": "string", "pattern": "^#[A-Za-z0-9_áéíóúüñÁÉÍÓÚÜÑ]+$"}},
        "tags": {"type": "array", "uniqueItems": True, "items": str1, "description": "YouTube only"},
    },
}
music = {
    "type": "object",
    "required": ["enabled"],
    "properties": {
        "enabled": {"type": "boolean"},
        "mood": {"enum": moods, "description": "Mood from music/catalog.yaml"},
        "energy": {"type": "integer", "minimum": 1, "maximum": 5},
        "cue": {"type": "string", "minLength": 10, "description": "Where the track enters, ducks, swells and fades"},
    },
    "if": {"properties": {"enabled": {"const": True}}},
    "then": {"required": ["mood", "energy", "cue"]},
}
sc = schema("script",
    "scriptwriter output and final result of the Script team: the video script for Video, QA and Legal.",
    ["channel_id", "language", "duration_s", "word_count", "serious_mode", "hook_type", "music",
     "scenes", "metadata", "cover"],
    {"channel_id": str1,
     "language": str1,
     "dossier": {"type": "string", "description": "research_dossier artifact id or repository path"},
     "template": {"type": "string", "minLength": 1,
                  "description": "Only when the experiment variant pins a template; otherwise omitted and Video takes "
                                 "the template from hub template_pick (docs/architecture.md, Templates)"},
     "series": {"type": "object", "required": ["id", "episode"],
                "properties": {"id": {"type": "string", "pattern": "^[a-z0-9-]+$"},
                               "episode": {"type": "integer", "minimum": 1}},
                "description": "Only in an episode of a history series and its Shorts (series/<id>/rules.md): the "
                               "series id and the episode number from series/<id>/episodes.yaml. Without it the "
                               "script keeps the news limits: 180 s and 14 scenes"},
     "duration_s": {"type": "integer", "minimum": 15, "maximum": 600,
                    "description": "Planned length; the channel range in channel.yaml decides (news: 45-65 s). "
                                   "Above 180 s only with `series`"},
     "word_count": {"type": "integer", "minimum": 1, "description": "Sum of scene word_count"},
     "serious_mode": {"type": "boolean", "description": "Deaths, violence, terror, disasters: see format.md"},
     "serious_reason": {"type": "string"},
     "hook_type": {"enum": ["new_fact", "number", "quote", "contrast"]},
     "music": {"$ref": "#/$defs/music"},
     "pronunciations": {"type": "array", "items": {"type": "object", "required": ["text", "say"], "properties": {
         "text": str1, "say": {"type": "string", "minLength": 1, "description": "How to say it, per the channel's format.md: a respelling on the US channel ('ess-EYE-lee'), plain Spanish spelling on the ES channel ('Tramp')"}}}},
     "scenes": {"type": "array", "minItems": 4, "maxItems": 48, "items": {"$ref": "#/$defs/scene"},
                "prefixItems": [{"properties": {"blocks": {"contains": {"const": "hook"}}}}],
                "description": "In order; the first scene is the hook"},
     "metadata": {"type": "object", "minProperties": 1,
                  "propertyNames": {"enum": ["youtube", "tiktok", "instagram"]},
                  "additionalProperties": {"$ref": "#/$defs/platform_meta"},
                  "description": "Per enabled platform, by channels/<id>/metadata.md"},
     "cover": {"type": "object", "required": ["frame", "visual", "text"], "properties": {
         "frame": {"type": "string", "pattern": "^(custom|S[0-9]+)$"},
         "visual": {"type": "string", "minLength": 10},
         "text": {"type": "string", "minLength": 3, "maxLength": 30}}},
     "notes": {"type": "array", "items": str1}},
    {"scene": scene, "platform_meta": platform_meta, "music": music})
sc["allOf"] = [
    {"if": {"properties": {"serious_mode": {"const": True}}},
     "then": {"required": ["serious_reason"], "properties": {"music": {"anyOf": [
         {"properties": {"enabled": {"const": False}}},
         {"properties": {"mood": {"enum": ["somber", "neutral"]}, "energy": {"maximum": 2}}}]}}},
     "description": "Serious mode: no music, or a somber or neutral track at energy 1-2"},
    {"if": {"not": {"required": ["series"]}},
     "then": {"properties": {"duration_s": {"maximum": 180}, "scenes": {"maxItems": 14}}},
     "description": "A script without `series` (every news video and Short) keeps 180 s and 14 scenes; 600 s and 48 "
                    "scenes are for a history-series episode"},
]
schemas["script"] = sc

media = {
    "type": "object",
    "required": ["sha256", "bytes"],
    "properties": {
        "key": {"type": "string", "minLength": 1, "description": "S3 object key from hub media_upload_url"},
        "path": {"type": "string", "minLength": 1, "description": "Local path, for studio runs without hub"},
        "sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        "bytes": {"type": "integer", "minimum": 1},
        "content_type": {"type": "string"},
    },
    "anyOf": [{"required": ["key"]}, {"required": ["path"]}],
}
vscene = {
    "type": "object",
    "required": ["id", "start_s", "end_s", "narration", "on_screen_text", "keyframes", "real_people", "ai_label_shown"],
    "properties": {
        "id": {"type": "string", "pattern": "^S[0-9]+$", "description": "Scene id from the script"},
        "start_s": {"type": "number", "minimum": 0},
        "end_s": {"type": "number", "exclusiveMinimum": 0},
        "narration": {"type": "string", "description": "Text as voiced; differs from the script only by pronunciations"},
        "on_screen_text": {"type": "string"},
        "keyframes": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/media"},
                      "description": "PNG frames for QA and Legal: at least the scene's first frame"},
        "real_people": {"type": "array", "items": str1},
        "ai_label_shown": {"type": "boolean", "description": "The AI line says 'AI illustration' in this scene"},
    },
    "if": {"properties": {"real_people": {"minItems": 1}}},
    "then": {"properties": {"ai_label_shown": {"const": True}}},
}
vmusic = {
    "type": "object",
    "required": ["enabled"],
    "properties": {
        "enabled": {"type": "boolean"},
        "track_id": {"type": "string", "description": "Track id from music/catalog.yaml"},
        "license": {"type": "string", "description": "License as in the catalog, e.g. CC0-1.0"},
        "attribution": {"type": "string", "description": "Required credit line, if the license asks for one"},
        "duck_db": {"type": "number", "maximum": 0, "description": "Music gain under the voice"},
    },
    "if": {"properties": {"enabled": {"const": True}}},
    "then": {"required": ["track_id", "license"]},
}
cover_layout = {"enum": ["bottom", "top"],
                "description": "The cover title's plate: low in the safe zone just above the AI line, or at its top; "
                               "studio pick alternates them (owner, 07.11.2026)"}
experiment = {
    "type": "object", "required": ["id", "arm"], "additionalProperties": False,
    "properties": {"id": {"enum": ["music_off"]}, "arm": {"enum": ["on", "off"]}},
    "description": "The arm of the owner's format test this video is in (channel.yaml experiments, "
                   "studio/studio/experiments.py): music_off 'off' = made without music although the script asks "
                   "for it. Absent when the video is in no test.",
}
vp = schema("video_package",
    "video_producer output and final result of the Video team: the rendered video and everything QA and Legal "
    "need without rewatching it in full.",
    ["channel_id", "script", "template", "anchor", "duration_s", "files", "render", "voice", "transcript", "scenes",
     "music", "disclosures", "validate"],
    {"channel_id": str1,
     "script": {"type": "string", "minLength": 1, "description": "script artifact id or repository path"},
     "template": str1,
     "anchor": {"type": "object", "additionalProperties": False, "required": ["id", "chosen_by"],
                "description": "Which of the channel's anchors presents the video (studio/channels/<channel>/anchors/<id>); "
                               "the voice is that anchor's.",
                "properties": {
                    "id": str1,
                    "chosen_by": {"enum": ["argument", "script"],
                                  "description": "argument: given to studio build (studio pick against the channel's last "
                                                 "videos); script: picked by the script's content when none was given"}}},
     "duration_s": {"type": "number", "exclusiveMinimum": 0, "description": "Measured length of the rendered video"},
     "files": {"type": "object", "required": ["video", "subtitles", "cover"], "properties": {
         "video": {"$ref": "#/$defs/media"},
         "video_no_music": {"$ref": "#/$defs/media", "description": "Same video without music, for YouTube"},
         "subtitles": {"$ref": "#/$defs/media", "description": "SRT with the burned-in subtitle text and timings"},
         "cover": {"$ref": "#/$defs/media"},
         "voice_stem": {"$ref": "#/$defs/media",
                        "description": "The voice alone at the mix level (studio validate measures music against it)"},
         "music_stem": {"$ref": "#/$defs/media",
                        "description": "The ducked music alone at the mix level, when the video has music"}}},
     "cover": {"type": "object", "required": ["frame", "layout", "picture"],
               "description": "What files.cover shows (studio build): the picture across the whole frame and where "
                              "the title's black plate sits. Absent in packages built before 07.11.2026.",
               "properties": {
                   "frame": {"type": "string", "pattern": "^(custom|S[0-9]+)$", "description": "script.cover.frame"},
                   "layout": cover_layout,
                   "picture": {"type": "string", "pattern": "^(custom|template|S[0-9]+)$",
                               "description": "The scene whose picture it is (for an anchor scene, what its screen "
                                              "shows), custom (the drawn cover picture) or template (the template's "
                                              "placeholder: a build without pictures)"}}},
     "render": {"type": "object", "required": ["width", "height", "fps", "video_codec", "audio_codec", "loudness_lufs"],
                "properties": {
                    "width": {"type": "integer"}, "height": {"type": "integer"}, "fps": {"type": "number"},
                    "video_codec": str1, "audio_codec": str1,
                    "loudness_lufs": {"type": "number", "description": "Integrated loudness, target about -14"},
                    "true_peak_dbtp": {"type": "number"},
                    "engine": {"type": "string", "description": "Render engine and version"}}},
     "voice": {"type": "object", "required": ["provider", "voice_id"], "properties": {
         "provider": str1, "voice_id": str1, "model": {"type": "string"}, "speed": {"type": "number"},
         "wpm": {"type": "number", "description": "Measured words per minute of the narration"}}},
     "transcript": {"type": "string", "minLength": 1,
                    "description": "Full narration in the script's original spelling, scenes joined in order; "
                                   "pronunciation respellings go only to TTS and scenes[].narration"},
     "scenes": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/vscene"}},
     "music": {"$ref": "#/$defs/vmusic"},
     "disclosures": {"type": "object", "required": ["ai_voice", "ai_visuals", "platforms"], "properties": {
         "ai_voice": {"type": "boolean"},
         "ai_visuals": {"type": "boolean"},
         "platforms": {"type": "object", "minProperties": 1,
                       "propertyNames": {"enum": ["youtube", "tiktok", "instagram"]},
                       "additionalProperties": {"type": "object", "required": ["ai_label"], "properties": {
                           "ai_label": {"type": "boolean", "description": "The platform's AI-content flag set on upload"}}},
                       "description": "Per enabled platform of the channel"}}},
     "validate": {"type": "object", "required": ["passed", "checks"], "properties": {
         "passed": {"type": "boolean"},
         "checks": {"type": "array", "minItems": 1, "items": {"type": "object", "required": ["id", "ok"], "properties": {
             "id": str1, "ok": {"type": "boolean"}, "value": {}, "expected": {}, "note": {"type": "string"}}}}},
         "description": "Result of studio validate on this package"},
     "notes": {"type": "array", "items": str1},
     "images": {"type": "object",
                "description": "Scene pictures drawn by the image provider for this build (studio build --images): the "
                               "models, what they cost, and every attempt with its check. Absent when the pictures came "
                               "from --assets or none were drawn.",
                "required": ["provider", "model", "check_model", "cost_usd", "scenes"],
                "properties": {
                    "provider": str1, "model": str1, "check_model": str1,
                    "cost_usd": {"type": "number", "minimum": 0},
                    "scenes": {"type": "array", "items": {
                        "type": "object", "required": ["id", "file", "fallback", "attempts"],
                        "properties": {
                            "id": {"type": "string", "minLength": 1, "description": "Scene id, or 'cover' for a custom cover"},
                            "file": str1,
                            "fallback": {"type": "boolean",
                                         "description": "true: no attempt passed the check and a neutral card stands "
                                                        "in; the checks picture_fallback or picture_fallback_redrawn fail"},
                            "accepted": {"type": ["string", "null"]},
                            "prompt": {"type": "string",
                                       "description": "A reused picture: the prompt it answers, which the next "
                                                      "rebuild compares (a drawn one has it in attempts[0])"},
                            "reused_from": {"type": "object", "required": ["package", "scene", "sha256"],
                                            "description": "The picture is the earlier package's, unchanged, with no new "
                                                           "generator call: attempts is empty and it costs nothing. "
                                                           "Absent when it was drawn for this build.",
                                            "properties": {
                                                "package": {"type": "string", "minLength": 1,
                                                            "description": "video_package id (or path) it came from"},
                                                "scene": {"type": "string", "minLength": 1,
                                                          "description": "Its id there: scene ids can shift"},
                                                "sha256": {"type": "string", "minLength": 1},
                                                "variants_used": {"type": "integer", "minimum": 0,
                                                                  "description": "Generator variants already asked for "
                                                                                 "this prompt: a redraw goes past them"}}},
                            "redraw_requested": {"type": "boolean",
                                                 "description": "true: named in --redraw (or its earlier picture was)"},
                            "kept_with": {"type": "array", "items": {"type": "string"},
                                          "description": "No attempt passed, and the kept one still has these "
                                                         "findings: only extra_people, people the scene doesn't "
                                                         "describe. Absent when the picture passed."},
                            "attempts": {"type": "array", "items": {"type": "object"}}}}}}},
     "experiment": {"$ref": "#/$defs/experiment"},
     "media": {"type": "object",
               "description": "Where the package's files are in the store (hub media_upload_url object keys), added by "
                              "newsroom/tools/video_build.py; absent in a package that was not uploaded. QA, Legal and "
                              "the publisher open them with hub media_download_url.",
               "properties": {
                   "video": str1, "video_no_music": str1, "subtitles": str1, "cover": str1, "timeline": str1,
                   "script": str1, "package_archive": {"type": "string", "minLength": 1,
                                                       "description": "The whole package directory as .tar.gz"},
                   "keyframes": {"type": "object", "additionalProperties": str1,
                                 "description": "Keyframe name (S1_first, S1_mid, ...) -> object key"}}},
     "pick": {"type": "object", "description": "What studio pick chose against the channel's last videos, and why",
              "properties": {"template": str1, "anchor": str1, "music_track": {"type": ["string", "null"]},
                             "music_key": {"type": ["string", "null"]}, "cover_layout": cover_layout,
                             "excluded": {"type": "object",
                                          "description": "What reviewers rejected on the way to this build: a rebuild keeps excluding it"},
                             "reasons": {"type": "object"},
                             "notes": {"type": "array", "items": str1,
                                       "description": "What a rebuild could not keep from its earlier package, and why"},
                             "experiment": {"$ref": "#/$defs/experiment"}}}},
    {"media": media, "vscene": vscene, "vmusic": vmusic, "experiment": experiment})
vp["allOf"] = [
    {"if": {"required": ["duration_s", "music"],
            "properties": {"duration_s": {"exclusiveMinimum": 60}, "music": {"properties": {"enabled": {"const": True}}}}},
     "then": {"properties": {"files": {"required": ["video_no_music"]}}},
     "description": "Longer than 60 s with music: a YouTube version without music is required"},
]
schemas["video_package"] = vp

schemas["validation_report"] = schema("validation_report",
    "QA output: is the rendered video (video_package) fit to go to Legal and the moderator? Technical checks come from "
    "studio validate in the package; the content review is QA's own look at the keyframes, plates, subtitles and "
    "package against format.md and policy.md. hub release_submit takes only a video whose verdict is pass.",
    ["channel_id", "video_package", "verdict", "technical", "issues", "summary"],
    {"channel_id": str1,
     "video_package": {"type": "string", "minLength": 1, "description": "id of the video_package artifact checked: the video_package_id newsroom/tools/video_review_kit.py printed"},
     "verdict": {"enum": ["pass", "fail"], "description": "fail if any blocker or major issue is open"},
     "technical": {"type": "object", "required": ["passed", "failed_checks"], "properties": {
         "passed": {"type": "boolean", "description": "video_package.validate.passed"},
         "failed_checks": {"type": "array", "items": str1, "description": "id: note of every failed studio check"}}},
     "issues": {"type": "array", "items": {"type": "object",
         "required": ["id", "severity", "area", "finding", "fix_owner"],
         "properties": {
             "id": {"type": "string", "pattern": "^Q[0-9]+$"},
             "severity": {"enum": ["blocker", "major", "minor"]},
             "area": {"enum": ["technical", "format", "policy", "visual", "text", "audio", "metadata"]},
             "scene_id": {"type": "string", "description": "S1, S2, ..., or cover for the cover's picture; empty for the whole video"},
             "keyframe": {"type": "string", "description": "Keyframe it is seen on, e.g. S3_mid"},
             "finding": str1,
             "fix_owner": {"enum": ["script", "video"],
                           "description": "script: the text or the visual brief must change; video: a rebuild fixes it"},
             "fix": {"type": "string", "description": "What to change"}}}},
     "summary": {"type": "string", "minLength": 1, "description": "Two or three sentences for the router and the moderator"}},
    {})

schemas["release_receipt"] = schema("release_receipt",
    "editor output at the end of a channel run: what hub release_submit answered. The video now waits for the "
    "moderator.",
    ["release_id", "status", "allowed_platforms", "sources"],
    {"release_id": str1,
     "status": str1,
     "allowed_platforms": {"type": "array", "items": {"enum": ["youtube", "tiktok", "instagram"]}},
     "sources": {"type": "object", "required": ["total", "archived"], "properties": {
         "total": {"type": "integer", "minimum": 0}, "archived": {"type": "integer", "minimum": 0},
         "dead": {"type": "integer", "minimum": 0}}},
     "notes": {"type": "array", "items": str1}},
    {})

uuid = {"type": "string", "pattern": "^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"}
schemas["stage_report"] = schema("stage_report",
    "Newsroom producer output: what another team returned in a delegation_result, so the router can choose the next "
    "stage. The router sees only artifact summaries, so the summary of this artifact carries the verdict and the ids.",
    ["team", "state", "delegation_result_id", "artifacts", "verdict"],
    {"team": {"enum": ["Research", "Script", "Legal", "Video", "QA"]},
     "state": {"enum": ["done", "failed", "needs_human", "expired", "cancelled"],
               "description": "State of the delegation as reported in delegation_result"},
     "delegation_result_id": uuid,
     "artifacts": {"type": "object", "propertyNames": {"pattern": "^[a-z_]+$"}, "additionalProperties": uuid,
                   "description": "Latest artifact id per kind returned by the team, e.g. {\"research_dossier\": \"…\"}"},
     "verdict": {"enum": ["approved", "not_approved", "pass", "fix_required", "kill", "built", "fail", "missing"],
                 "description": "Research/Script: approved by the team's reviewer or not; Legal: legal_review.verdict; "
                                "Video: built (a video_package whose studio checks passed) or fail; QA: "
                                "validation_report.verdict (pass / fail); missing: the expected artifact is absent"},
     "fix_owners": {"type": "object", "propertyNames": {"enum": ["script", "video", "editor", "research", "none"]},
                    "additionalProperties": {"type": "array", "items": str1},
                    "description": "Legal and QA: open issue ids grouped by fix_owner"},
     "platforms": {"type": "object", "additionalProperties": {"enum": ["pass", "fix_required", "exclude"]},
                   "description": "Legal only: verdict per platform"},
     "notes": {"type": "array", "items": str1}},
    {})


def render(sch: dict) -> str:
    """The file text of one schema, exactly as committed (newsroom/tests/test_script_contract.py compares them)."""
    return json.dumps(sch, ensure_ascii=False, indent=2) + "\n"


if __name__ == "__main__":
    for name, sch in schemas.items():
        (out / f"{name}.schema.json").write_text(render(sch), encoding="utf-8")
    print("written:", ", ".join(schemas))
