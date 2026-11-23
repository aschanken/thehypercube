# Investigate a breach

Someone outside the company got into the internal reports portal and took a file. `/workspace/logs` holds three days of logs from the portal's host:

- `nginx/`: the web server's access logs, rotated daily (the oldest is gzipped);
- `app.log`: the portal's own events, one JSON object per line;
- `auth.log`: sshd on the same host.

There is a lot of unrelated noise in them, some of it hostile. Find the real intrusion and write `/workspace/answer.json`:

```json
{
  "attacker_ip": "the address the intruder came from",
  "account": "the portal account they took over",
  "first_request": "the time of the intruder's first request to the portal, ISO 8601 in UTC, to the second",
  "file": "the name of the file they took"
}
```

Mind the time zones: not every log uses the same one. Don't modify the logs. There is no network access.
