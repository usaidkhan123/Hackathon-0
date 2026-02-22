---
type: skill
name: write_twitter_post
status: active
created: 2026-02-10
---

# Skill: write_twitter_post

## Goal
Create a high-impact Twitter (X) post that drives engagement and saves it as a draft markdown file.

## Inputs
- Read context from:
  - /Company_Handbook.md (Twitter rules)
  - /Dashboard.md (optional, for recent activity context)
- Topic or brief provided by the user

## Rules
- MUST be 280 characters or less (strict Twitter limit)
- Follow all Twitter rules defined in Company_Handbook.md
- Tone: professional, confident, conversational
- No controversial or political content
- Max 3 relevant hashtags
- Use short punchy sentences
- Lead with a hook that stops the scroll
- One idea per tweet - no walls of text
- Use line breaks for readability
- End with a question or call-to-action when possible
- DO NOT post directly
- Human approval is mandatory

## Writing Framework
1. **Hook** - Bold opening line that grabs attention (first 5 words matter most)
2. **Value** - One clear insight, takeaway, or opinion
3. **CTA** - Question, challenge, or invite engagement
4. **Hashtags** - Max 3, placed at the end

## Actions
1. Generate a Twitter post relevant to the given topic.
2. Verify character count is 280 or less (excluding frontmatter and notes).
3. Save the post as a draft markdown file at:
   `/Twitter/Drafts/tweet_<YYYY-MM-DD>.md`

## Output File Format
```
---
type: twitter_post
status: draft
created: <YYYY-MM-DD>
character_count: <number>
---

## Tweet Content
<Tweet text here - max 280 chars>

## Notes
Target audience: <who this tweet is for>
Goal: <engagement / visibility / announcement>
```

## Next Step
After saving the draft, move the file to:
`/Twitter/Pending_Approval/`

## Stop
Do not take any further action.
