const SPAM_THRESHOLD = 10; // Number of identical comments to trigger lock
const TIME_WINDOW_MINUTES = 10; // Time window to check for spam

async function detectSpamComments({ github, context, issueNumber }) {
  try {
    // Get all comments for the issue
    const comments = await github.rest.issues.listComments({
      owner: context.repo.owner,
      repo: context.repo.repo,
      issue_number: issueNumber,
      per_page: 100
    });

    // Group comments by content
    const commentGroups = {};
    const now = new Date();
    
    for (const comment of comments.data) {
      if (!comment.body) continue;
      
      // Skip comments from the issue author (likely legitimate)
      if (comment.user.id === context.issue.user.id) continue;
      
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
