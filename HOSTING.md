# Hosting for friends

How to let friends play on your server, step by step. You need no knowledge of networks. If you haven't started the game with
**Play alone** yet, do that first: [Getting started](GETTING-STARTED.md).

- **Friends in the same house:** [part 1](#1-friends-in-the-same-house). About 5 minutes.
- **Friends in another house:** do part 1, then [part 2](#2-friends-in-another-house). About 20 minutes, mostly in your router.

> **We haven't tested a match between two homes ourselves yet.** The steps below follow from how the server works. If you try it,
> please open an issue and tell us how it went, also if it simply worked.

Only host for people you know. As long as part 2 is set up, anyone on the internet who finds your address can reach your server.

## 1. Friends in the same house

**You**, on the PC that is the server:

1. Double-click **Host a server**. (Not the desktop icon: that one starts a server for you alone.)
2. It asks which address your friends connect to. Press **Enter**.
3. If Windows asks about its firewall, tick **Private networks** and click **Allow**.
4. It makes **Ironsight-for-friends.zip** and shows it to you in its folder. Send that file to your friends.
5. Keep the black window open. It is the server.

**A friend**, on their own PC, with their own copy of the game:

1. Right-click the ZIP you sent, choose **Extract All...**, and open the new folder.
2. Double-click **Install Ironsight**. It shows your server's address and asks whether they trust you.
3. Open the new **Ironsight Original** icon on the desktop.
4. The first time, choose **CREATE ACCOUNT**, fill in the four lines, and press **CREATE AND PLAY**. After that, **SIGN IN**.

**To meet in a match:** pick the same mode at the same time. Or one of you makes a room with **Create Match**, and the others join it.
On Windows, a server plays one match at a time.

## 2. Friends in another house

Your router keeps everybody outside your home away from your PCs. You have to tell it to let four things through to the PC that is
the server. This is called **port forwarding**.

### Step A: look whether it can work at all

1. On the server's PC, search the web for "what is my IP". Note the address with **four numbers and dots**, like `203.0.113.7`. That is
   your **public address**. (A long one with letters and colons is IPv6. This server doesn't use it.)
2. Open your router's menu. Its address is often on a sticker on the router. Look for the router's own internet address, often called
   **WAN IP** or **Internet IP**.
3. Compare the two.

- **They are the same:** go on with step B.
- **They are different:** port forwarding on this router alone won't work. See
  [When your address is shared](#when-your-address-is-shared-cgnat).

### Step B: give the server's PC a fixed place at home

**Host a server** shows your PC's address at home. It often starts with `192.168.`. The router can give the PC another one some day,
and then the forwarding goes nowhere. In the router's menu, look for **DHCP reservation**, **Address reservation** or "always give
this device the same address", and switch it on for this PC.

### Step C: forward the four ports

In the router's menu, look for **Port forwarding**, **Virtual server** or **NAT**. Every router looks different: search the web for
your router's name and "port forwarding". Add these four, each to the address of the server's PC from step B:

| Port, outside and inside the same | Type | What it is for |
| --- | --- | --- |
| 31443 | TCP | the game signs in |
| 31444 | TCP | lobby, rooms and matches |
| 31445 | **UDP** | moving and shooting |
| 31446 | TCP | accounts, and the launcher's sign-in |

Mind the third one: it is **UDP**, not TCP. Nothing else has to be opened. Never put your PC in the router's "DMZ": that opens
all of it.

### Step D: Windows' firewall

Windows asks the first time you start **Host a server**. Tick **Private networks** and click **Allow**. If it didn't ask, or you
said no:

1. Open **Windows Security**, then **Firewall & network protection**, then **Allow an app through firewall**.
2. Click **Change settings**. Find **python.exe** in the list and tick it, and **Private** beside it. If it isn't there, use
   **Allow another app**: the black window shows the full path of the program to choose.
3. Go back to **Firewall & network protection**. Beside the network you use it has to say **Private network**. If it says *Public
   network*, and this is your own home, click the network and change it to Private.

After an update of Ironsight Original, Windows may ask again, because the program is in a new folder then.

### Step E: make the ZIP with your public address

1. Close the black window if it is open.
2. Double-click **Host a server**. When it asks for the address, type your **public address** from step A and press Enter.
3. Send your friends the new **Ironsight-for-friends.zip**. Only send it to them directly: your address is in it.

Your friends do the same four steps as in part 1. They don't have to change anything in their own router.

## Check whether a port is open

Your server has to be running. Do it from **outside** your home: ask your friend.

1. The friend opens the Start menu, types `powershell` and presses Enter.
2. They type this, with your public address in place of the example, and press Enter:

   ```
   Test-NetConnection 203.0.113.7 -Port 31443
   ```

3. The last line says `TcpTestSucceeded`. **True**: the port is open. **False**: it isn't.
4. The same again with `31444` and `31446`.

Web pages that check ports do the same, also for TCP only. **The UDP port 31445 can't be checked this way.** You notice it in a match:
if a friend can sign in but can't move or hit anything, it is the UDP port.

| What you find | Where to look |
| --- | --- |
| All three are False | Is the black window open? Then step A (shared address), step B (did the PC's address change?) and step D (firewall). |
| One or two are False | A typing mistake in that line in the router: the number, the type or the PC's address. |
| All three are True, but the launcher says "Not reachable" or "Offline" | Your friend has a ZIP with an old address. Send the newest one. |
| Signing in works, moving and shooting doesn't | Port 31445. It has to be **UDP** in the router. |

## When your address is shared (CGNAT)

There aren't enough addresses with four numbers for everybody. Some internet providers therefore put many homes behind one. This is
called **CGNAT**. You have it if the router's own internet address differs from the one the web shows, mostly if it lies
between `100.64.0.0` and `100.127.255.255`. Mobile internet nearly always works like this. Port forwarding can't work
then, because the provider's own router stands in front of yours.

What you can do:

- **Ask your provider** for "a public IPv4 address of my own". Some give it for free, some charge for it.
- **Let a friend host** whose connection can do it.
- **Use a VPN program that joins your PCs into one private network**, such as Tailscale. You and your friends install it and join the
  same network. Start **Host a server** and type the address that this program gives your PC. You need no port forwarding then: skip
  steps A to C. If friends still can't connect, Windows may treat that network as a public one: in step D, tick **Public** for
  python.exe too. Take that tick away again before you use the PC in a hotel or another strange network.

**Two routers at home** look the same: the first one's internet address then often starts with `192.168.` or `10.`. That happens when the
provider's box and your own router stand one behind the other. Forward the four ports in both (in the outer one to the inner router's
address), or set the provider's box to "bridge mode".

Don't use a tunnel service that makes every player look like your own PC (`127.0.0.1`). The server can't tell a stranger who guesses
passwords from you then.

## Good to know

- **Your public address can change**, often when the router restarts. Then start **Host a server** again, type the new one, and send
  the new ZIP.
- **A friend in your own house** may not get in with the ZIP for outside: some routers don't let you reach your own public address
  from inside. Make their ZIP first (press Enter at the question), and copy it somewhere else before you make the other one. Both
  work with the same server.
- **When all your friends have an account**, you can close the door for new ones: add the line `"new_accounts": false,` to the
  settings file. The [admin guide](ADMIN.md#change-the-rules) shows how.
- **When you stop hosting**, take the four lines out of the router again.
- **Passwords:** tell your friends to use one they use nowhere else. Whoever runs a server controls it.
- **If you started the server with commands** ([By hand](docs/local_server.md#by-hand)), the ports are others: 32443, 32444 and 32446 TCP,
  and 32445 UDP.

## Still doesn't work?

Open an issue on the project's **Issues** page. Say which step you are at, and add a screenshot of the window.
**Cover every internet address in it first**, and never post passwords, the `data` folder or `events.jsonl`.
