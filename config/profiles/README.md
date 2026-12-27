# Device Profiles (config/profiles/*.json)

Device profiles define how PAN CAT connects to, authenticates with, and navigates a device's WebUI. Each device in the inventory stores only a profile_id string, which maps to config/profiles/<profile_id>.json.

## Adding a New Device Profile

1. Copy the existing template:

    cp config/profiles/panos-webui.json config/profiles/<new-profile-id>.json

2. Update profile_id (must match the filename without .json), vendor, family, and the selectors/paths for the target WebUI.
3. Verify the file is valid JSON and restart the backend if needed.

---

## Field Reference

### Top-Level Metadata

| Field | Type | Description |
| :--- | :--- | :--- |
| profile_id | string | Unique identifier for the profile. Must match the filename without .json (e.g., panos-webui -> panos-webui.json). |
| vendor | string | Vendor name (lowercase), e.g., "paloalto". |
| family | string | Product family or OS name (lowercase), e.g., "panos". |
| auth_method | string | Authentication flow used by the browser service (currently "form" for WebUI login forms). |
| landing_path | string | URL path appended to https://<ip>:<port> to reach the login page (e.g., "/php/login.php"). |

### timeouts

All values are in milliseconds (ms).

| Field | Default (panos-webui) | Description |
| :--- | :--- | :--- |
| connect_ms | 15000 | Max time to wait for the initial TCP/HTTPS connection to the device. |
| login_ms | 20000 | Max time to wait for the login submission to complete and reach an authenticated or error state. |
| navigation_ms | 20000 | Max time to wait for a page transition when jumping to a route in navigation_map. |
| readiness_ms | 15000 | Max time to wait for the target page DOM to settle before reading or interacting with it. |

### selectors

Standard CSS selectors used by Playwright to interact with the WebUI. Comma-separated selectors act as fallbacks (first match wins).

| Field | Type | Description |
| :--- | :--- | :--- |
| username | string | Selector for the username input field (e.g., "input[name='user'], #user"). |
| password | string | Selector for the password input field (e.g., "input[name='passwd'], #passwd"). |
| submit | string | Selector for the login button (e.g., "button[type='submit'], input[type='submit'], #submit"). |
| authenticated_markers | string[] | List of selectors that indicate a successful login once visible (e.g., top navbar or header frame). |
| login_error_markers | string[] | List of selectors that indicate a failed login (e.g., invalid credentials banner or alert box). |

### navigation_map

A key-value map of logical target names -> WebUI route fragments or paths. Keys represent the logical sections PAN CAT knows how to visit during discovery and collection; values are appended to the device base URL.

| Key | Example Value | Purpose |
| :--- | :--- | :--- |
| dashboard | "#/" | Main landing dashboard after login. |
| policies_security | "#/policies/security" | Security policy rules table. |
| objects_addresses | "#/objects/addresses" | Address objects list. |
| network_interfaces | "#/network/interfaces" | Network interfaces configuration. |
| device_setup | "#/device/setup" | Device setup/system settings page. |

When adding a new device type, keep the same logical keys where equivalent pages exist so downstream discovery and audit workflows remain consistent.
