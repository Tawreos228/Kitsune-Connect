# Protocol compatibility

The Windows x64 build pins sing-box 1.14.8, Xray 26.11.9, AmneziaWG 2.0.1, Mieru 3.40.0 and Juicity 0.5.0. Kitsune uses sing-box for routing and connects to Xray, Mieru and Juicity clients through authenticated SOCKS listeners on loopback. AmneziaWG uses its Windows service and IKEv2 uses Windows VPN. [sing-box release](https://github.com/SagerNet/sing-box/releases/tag/v1.14.8) · [Xray release](https://github.com/XTLS/Xray-core/releases/tag/v26.11.9) · [Mieru release](https://github.com/enfein/mieru/releases/tag/v3.40.0) · [Juicity release](https://github.com/juicity/juicity/releases/tag/v0.5.0)

| Protocol | Profile input | Local verification |
| --- | --- | --- |
| VLESS | Link, Clash/Mihomo, editor | LAN HTTP and UDP for TCP, TLS and Reality with Vision, WebSocket, gRPC and HTTPUpgrade. Xray also carried both for XHTTP and ML-KEM-768 Encryption over XHTTP and RAW. |
| VMess | Link, Clash/Mihomo, editor | LAN HTTP and UDP with WebSocket over TLS. |
| Trojan | Link, Clash/Mihomo, editor | LAN HTTP and UDP with TLS. |
| Shadowsocks | Link, Clash/Mihomo, editor | LAN HTTP and UDP with AEAD ChaCha20 and 2022 AEAD AES-128. |
| Hysteria 2 | Link, Clash/Mihomo, editor | LAN HTTP and UDP with Salamander and an explicitly trusted test certificate. |
| TUIC v5 | Link, Clash/Mihomo, editor | LAN HTTP and UDP with native and QUIC UDP relay modes. The explicit test certificate also passed verification. |
| WireGuard | Single-peer .conf, Clash/Mihomo, editor | The imported single-peer .conf carried LAN HTTP and UDP. |
| AmneziaWG | .conf | The Windows 2.0.1 service negotiated a LAN tunnel with range-based headers and carried HTTP and UDP. The temporary service and route were removed. |
| AnyTLS, NaiveProxy, SOCKS, HTTP CONNECT | Link, Clash/Mihomo, editor | LAN HTTP and UDP for AnyTLS and SOCKS5. Plain and TLS HTTP CONNECT and NaiveProxy over H2/H3 carried HTTP. NaiveProxy uses the Cronet DLL from the official sing-box archive. |
| Snell, Hysteria 1, SSH, ShadowTLS with Shadowsocks | Native sing-box JSON | LAN HTTP and UDP for Snell (v4 client to v5 server and v6) and Hysteria 1. SSH with public-key authentication and host-key pinning and Shadowsocks through ShadowTLS v3 carried HTTP. |
| OpenVPN | Self-contained .ovpn file, native sing-box JSON | Windows Kitsune reached an Ubuntu LAN server over both TCP and UDP transports. Each carried HTTP and UDP echo in Proxy mode. Windows TUN carried HTTP and removed the scoped route on disconnect. The TCP transport recovered after the server restarted while the client core stayed running. |
| OpenConnect | Native sing-box JSON | An imported AnyConnect profile carried LAN HTTP and UDP echo with DTLS enabled and with a TCP-only CSTP session. |
| MASQUE CONNECT-IP | masque:// link, Xray JSON | Windows Kitsune reached an Ubuntu LAN peer over HTTP/2 and HTTP/3 with a pinned certificate. Synthetic WARP profiles passed Xray config checks. |
| Tailscale | Native sing-box JSON | With Headscale on a separate host, Windows sing-box 1.14.8 carried HTTP and UDP through a Linux Tailscale 1.102.1 exit node. The same Windows build did not complete a WireGuard handshake with Linux 1.106.3. A separate sing-box 1.15.0-alpha.17 test carried HTTP and UDP through that 1.106.3 exit node. Kitsune packages 1.14.8. |
| IKEv2/IPsec | Existing IKEv2 entry in Windows VPN | Windows RAS established an EAP-MSCHAPv2 session to a LAN strongSwan gateway, carried HTTP and UDP, then disconnected the current-user profile. |
| Mieru | mieru:// or mierus:// link | Kitsune and the released Windows client carried HTTP to an Ubuntu LAN server over TCP and UDP. |
| Juicity | juicity:// link | Kitsune and the released Windows client carried HTTP and UDP to an Ubuntu LAN server over QUIC with certificate-chain pinning. |

Import a sing-box JSON file through **Servers → Import file**. The importer takes supported outbounds and endpoints, including proxy detours whose dependencies are present in the same file. Kitsune keeps ownership of its listeners, routes, DNS, and control API. Native profiles accept inline credentials and certificates.

Use **Servers → Import file** for a self-contained OpenVPN profile with inline CA, certificates, keys and optional TLS protection. If the file contains a bare `auth-user-pass` or `auth-nocache`, Kitsune asks for credentials when connecting. TAP, scripts and references to external credential or certificate files are unsupported.

For Tailscale, import a sing-box endpoint JSON with `type` set to `tailscale`, your `auth_key`, and the hostname or IP address of your `exit_node`. An optional HTTPS `control_url` selects a self-hosted control server. Kitsune stores each profile's Tailscale state separately. The import supports private exit-node client mode. [Tailscale endpoint reference](https://sing-box.sagernet.org/configuration/endpoint/tailscale/)

For IKEv2, create or provision a current-user IKEv2 connection in Windows, then choose it in the Kitsune server editor. Windows manages the certificate, saved credentials, DNS and routes for that session. When Windows requires interactive sign-in, a manual Kitsune connection opens the native credential dialog. The adapter targets the current user's phone book for both connecting and disconnecting.

Mieru carries TCP application traffic over either server transport specified in the share link. Kitsune limits the local SOCKS bridge to TCP because Mieru's UDP relay can bind beyond loopback. [Mieru SOCKS handler](https://github.com/enfein/mieru/blob/v3.40.0/pkg/socks5/handler.go)

The LAN checks ran with a 20 Mbit/s server egress cap. A 24 MiB direct HTTP transfer averaged 12.3 Mbit/s over Wi-Fi. Windows TUN verification used a route to one test address. Full default-route TUN, public network and NAT behavior, and Cloudflare WARP enrollment remain unverified.
