# Security

runpls is made to look at repositories that nobody has vetted yet. These would be vulnerabilities:

- code from a repository runs although nobody used `--fix`
- checking a local repository causes network traffic
- values from `.env` files show up in the output
- a file in a repository can send control sequences to the terminal
- a suggested command contains something harmful that came from a file in the repository

Please report them in private, with "Report a vulnerability" in the Security tab of this
repository. The latest release is the one that gets fixes.
