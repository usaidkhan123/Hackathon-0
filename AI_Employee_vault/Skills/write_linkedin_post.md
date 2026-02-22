---
type: skill
name: write_linkedin_post
status: active
created: 2026-02-09
---

# Skill: write_linkedin_post

## Goal
Create a professional LinkedIn post draft for business/project visibility and save it as a markdown file.

## Inputs
- Read context from:
  - /Company_Handbook.md
  - /Dashboard.md (optional, if relevant)

## Rules
- Follow all LinkedIn rules defined in Company_Handbook.md
- Tone: professional, friendly, simple language
- No controversial or political content
- Max 5 relevant hashtags
- DO NOT post directly
- Human approval is mandatory

## Actions
1. Generate a LinkedIn post relevant to current business/project activity.
2. Save the post as a draft markdown file at:
   `/LinkedIn/Drafts/post_<YYYY-MM-DD>.md`

## Output File Format
```
---
type: linkedin_post
status: draft
created: <ISO_TIMESTAMP>
---

## Post Content
<LinkedIn post text>

## Notes
Target audience: <who this post is for>
Goal: <visibility / sales / update>
```

## Next Step
After saving the draft, move the file to:
`/LinkedIn/Pending_Approval/`

## Stop
Do not take any further action.
