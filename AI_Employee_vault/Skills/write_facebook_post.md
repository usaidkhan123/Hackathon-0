---
type: skill
name: write_facebook_post
status: active
created: 2026-02-11
---

# Skill: write_facebook_post

## Goal
Create a professional Facebook post draft for business/project visibility and save it as a markdown file.

## Inputs
- Read context from:
  - /Company_Handbook.md
  - /Dashboard.md (optional, if relevant)

## Rules
- Follow all Facebook rules defined in Company_Handbook.md
- Tone: professional, friendly, and personable
- Character target: 500-2000 characters for best engagement
- Max 5 relevant hashtags
- Include relevant emojis for visual appeal
- No controversial or political content
- DO NOT post directly
- Human approval is mandatory

## Actions
1. Generate a Facebook post relevant to current business/project activity.
2. Save the post as a draft markdown file at:
   `/Facebook/Drafts/post_<YYYY-MM-DD>.md`

## Output File Format
```
---
type: facebook_post
status: draft
created: <ISO_TIMESTAMP>
---

## Post Content
<Facebook post text with emojis>

## Notes
Target audience: <who this post is for>
Goal: <visibility / engagement / update>
```

## Next Step
After saving the draft, move the file to:
`/Facebook/Pending_Approval/`

## Stop
Do not take any further action.
