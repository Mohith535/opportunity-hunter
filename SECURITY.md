# Security policy

## Reporting a problem

Please report security issues **privately**: open the repository's **Security** tab and choose
**Report a vulnerability**. Don't open a public issue for:

- a secret, token or chat id that has leaked into the code, the history or an Actions log
- a way to make the Telegram bot act for someone other than its owner
- injection through scraped content, for example a posting whose text changes what the bot does

I aim to reply within 7 days.

## How this repo handles secrets

The repository is public, and so are its GitHub Actions logs. Keys live in `.env` on the laptop
(git-ignored) or in repository secrets in the cloud, and they are never committed. The cloud run is
written so that it never prints your hunt target or anything from your resume.
