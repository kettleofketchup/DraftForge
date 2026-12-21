- Sign-up, tentative, decline and screenshot replies from Discord buttons now
  follow member notification preferences and write a delivery record linked to
  the DM. A member with closed DMs still gets an ephemeral reply, recorded as a
  fallback with error 50007, so staff can see who is unreachable. A member who
  opted out of sign-up receipts gets the reply as an ephemeral message instead
  of a DM. Reaction refusals, pending notices and ready-check replies are
  recorded the same way. Signing up on the website now sends the same DM to
  members who have not opted out. When an event requires ready-check
  confirmation, the sign-up DM says so; when the ready check sends a Ready
  button, this DM is the reachability check and is delivered regardless of
  opt-outs. (#512)
