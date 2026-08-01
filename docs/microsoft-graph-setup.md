# Microsoft Graph setup

CaptureNoteAgent uses OAuth 2.0 device code flow as a public desktop client. It does not use a client secret. The application owner performs the Entra registration once; end users only complete Microsoft sign-in and consent.

## Application owner setup

1. Open the Microsoft Entra admin center and create an app registration.
2. Select **Accounts in any organizational directory and personal Microsoft accounts** as the supported account type.
3. Copy the **Application (client) ID**. A desktop application's client ID is an identifier, not a secret, and may be included in the portable build.
4. Under **Authentication > Advanced settings**, enable **Allow public client flows**.
5. Under **API permissions**, add Microsoft Graph **Delegated permissions > Tasks.ReadWrite**. Do not add an application permission and do not create a client secret.
6. Put the client ID in CaptureNoteAgent's Microsoft Graph settings. CaptureNoteAgent uses the `common` tenant automatically.

Some organizations disable user consent. In that case, that organization's administrator must approve the delegated permission before its users can sign in. This is an organization policy requirement, not a portable application dependency.

## End-user flow

1. Open Settings and select **Microsoft Graph** for the schedule action.
2. Click **Sign in to Microsoft To Do**.
3. Complete the Microsoft authorization opened in the browser and consent to task access.

The refresh token is stored in Windows Credential Manager for the current Windows user. Signing out from CaptureNoteAgent removes that local credential. No certificate, Microsoft To Do CLI, Python, or separate OAuth helper is required.

## Current task mapping

When the capture decision contains a non-empty `schedule_message`, CaptureNoteAgent creates one task in the account's default Microsoft To Do list. The full sentence becomes the task title. The current version does not infer a Graph `dueDateTime` from phrases such as "tomorrow morning"; adding a real due date requires a later structured date/time extraction contract.
