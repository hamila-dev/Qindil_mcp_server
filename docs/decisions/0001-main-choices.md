# 0001: Main choices

**Context.** Any AI app can connect to Qindil, and what it reads is mostly about other people: the member's contacts.

| Choice | Instead of | Why | Cost |
|---|---|---|---|
| Only member tools | Also team admin tools | One wrong setting can't put admin tools on the internet | Admin work stays in the product's dashboard |
| A managed sign-in provider | Our own OAuth server | OAuth for AI apps is easy to get subtly wrong | One more vendor |
| Permissions stored in the product | Permissions in the token | AI apps rarely request custom scopes, and members need a place to change their mind | One extra call per request |
| Data through the product's member API | Direct database access | The same rules apply as in the product's own app | The product must offer 11 endpoints |
| Encrypted references | Real ids, or a table of random ids | Nothing to store, and a reference is useless to another member | Rotating the secret breaks open conversations |
| Counters in Redis, refuse when it is down | Allow when it is down | A limit that disappears during trouble is not a limit | Redis is required |
| Few writes, off by default, approval before sending | Full write access | Text in a contact's bio could trick the AI | Less automatic |
| Pattern rules for free text, with an optional model | Only a model | Rules are predictable and need no GPU | They don't recognise names or street addresses in a sentence |
