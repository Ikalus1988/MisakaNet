const SPAM_THRESHOLD = 10;
const MAX_PAGES = 20; // 2,000 comments: past this the check is not the right tool // Number of identical comments to trigger lock
const TIME_WINDOW_MINUTES = 10; // Time window to check for spam

async function detectSpamComments({ github, context, issueNumber }) {
  try {
    // **Paginate.** One page is the *oldest* 100 comments, so on a thread that has already
    // attracted spam (`#2874` carries 430) a single-page read cannot see the burst that matters —
    // and the burst is always the newest part. This is the same defect the repository's
    // `tests/test_github_list_reads_paginate.py` exists for; the fix there is `--paginate` on `gh`,
    // and here it is following the `Link` header until it stops.
    const comments = [];
    for (let page = 1; page <= MAX_PAGES; page++) {
      const batch = await github.rest.issues.listComments({
        owner: context.repo.owner,
        repo: context.repo.repo,
        issue_number: issueNumber,
        per_page: 100,
        page
      });
      comments.push(...batch.data);
      if (batch.data.length < 100) break;
    }

    // The issue's **author** is what "skip the reporter's own comments" needs, and `context.issue`
    // is the wrong place to read it: under `issues.commented` that object carries the comment, not
    // the issue. One extra call removes the guesswork.
    const issue = await github.rest.issues.get({
      owner: context.repo.owner,
      repo: context.repo.repo,
      issue_number: issueNumber
    });
    const authorId = issue.data.user && issue.data.user.id;

    // Group comments by content
    const commentGroups = {};
    const now = new Date();
    
    for (const comment of comments) {
      if (!comment.body) continue;
      
      // Skip comments from the issue author (likely legitimate)
      if (authorId && comment.user.id === authorId) continue;
      
      // Create a normalized version of the comment body for comparison
      const normalizedBody = comment.body.trim().toLowerCase();
      
      if (!commentGroups[normalizedBody]) {
        commentGroups[normalizedBody] = {
          body: comment.body,
          count: 0,
          users: new Set(),
          timestamps: []
        };
      }
      
      commentGroups[normalizedBody].count++;
      commentGroups[normalizedBody].users.add(comment.user.id);
      commentGroups[normalizedBody].timestamps.push(new Date(comment.created_at));
    }

    // Check each comment group for spam patterns
    for (const [body, group] of Object.entries(commentGroups)) {
      // Check if this comment appears too many times
      if (group.count >= SPAM_THRESHOLD) {
        // Check if all comments are from the same user (bot behavior)
        if (group.users.size === 1) {
          // Check if comments were posted in a short time window
          const latest = Math.max(...group.timestamps.map(d => d.getTime()));
          const earliest = Math.min(...group.timestamps.map(d => d.getTime()));
          const timeDiffMinutes = (latest - earliest) / (1000 * 60);
          
          if (timeDiffMinutes <= TIME_WINDOW_MINUTES) {
            // Check for known spam patterns (like Bitcoin wallet addresses)
            if (body.includes('bitcoin') || body.includes('bc1q') || body.includes('autonomous agent')) {
              console.log(`Spam detected: ${group.count} identical comments from same user in ${timeDiffMinutes.toFixed(1)} minutes`);
              return true;
            }
          }
        }
      }
    }

    return false;
  } catch (error) {
    console.error('Error detecting spam:', error);
    return false;
  }
}

module.exports = { detectSpamComments };
