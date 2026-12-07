# Menu presentation and navigation

InteractiveScope holds the chat of a Telegram update only while its handler is
executing; it resets the context in finally. InteractivePresentation applies
escaped HTML headings/labels and a unique last-row Home button only to responses
in that same chat. Signed callback values and existing action buttons are copied
without mutation. Scheduler/outbox tasks have no interaction context; saved
payloads, recommendations and workbook contents are not reformatted.

Universal-home is registered before personal FSM routers. /start, /menu and
nav:main clear transient FSM input without confirming import, unlink, settings
or other destructive operations. Old persistent preview nonces are not silently
confirmed by navigation; their existing ownership/expiry gates remain intact.
Home checks bot-message provenance and recalculates the user's current menu
permissions. It renders personal-only options for non-admins in private chats;
it never grants admin/clan access. Photo/file screens return via a new text
message because Telegram cannot edit a photo into text.

Full snapshot provenance and catalogue warnings are still accessible in the
paginated Data/API screen. Showing hall level from API as a labelled fallback
does not change export-derived denominators or calculation certainty.

No migrations, raw history modifications, catalogue changes or outbox requeue.
tests/test_ui_presentation.py is supplied for a later authorised test run; not
executed in this release. Static formatter/linter and compileall completed.
