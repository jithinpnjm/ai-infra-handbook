---
id: "tr-gpu-11"
title: "InfiniBand and fabric diagnostics"
sidebar_label: "11. InfiniBand and fabric diagnostics"
sidebar_position: 11
description: "How an InfiniBand fabric works and how to diagnose it: signaling and lane width, port states, LIDs, GUIDs, GIDs, partition keys, Virtual Lanes and credits, IP over InfiniBand, the Subnet Manager, routing and rails, the diagnostic tools, error counters, UFM alarms, and console troubleshooting cases."
---

# InfiniBand and fabric diagnostics

A GPU training job depends on a fast network between nodes. InfiniBand is the network type that most large AI clusters use for this traffic. It moves data straight from GPU or host memory to the remote machine, with very little work done by the CPU.

When a training job stalls, the first clue is often vague. The application logs say that a collective timed out. A collective is a group operation, such as an AllReduce, where every GPU must take part before any of them can continue. The timeout says that something did not finish. It does not say which link caused the delay.

This chapter teaches you how to find that link. It starts with the physical signal on the cable and works upward. It covers addressing, the rules that let two ports talk, the control plane that keeps the map of the fabric, and the tools that read the health of each part. The chapter ends with six console cases in the style of a live troubleshooting round.

The rule for the whole chapter is simple. Start with the lowest layer, check port state and lane width first, and use error counters over time before you blame the application.

## 6.27 InfiniBand fundamentals and addressing

![InfiniBand fabric basics](/img/tr/gpu-11/10-ib-basics.jpg)

*Figure 6.27.1. Subnet manager, addresses, port states, links and partitions.*

### Basics before you start

In simple words, InfiniBand is a high-speed network built for data centers and clusters. It is not Ethernet. It has its own cables, its own switches, and its own addresses. Each machine plugs into the fabric with a network card. On InfiniBand, that card is called a Host Channel Adapter, or HCA.

Some terms come up often in this part.

- Port. One connector on an HCA or a switch. A port can have one or more lanes.
- Lane. One pair of wires that carries data in one direction. A 4x link uses four lanes. A 1x link uses one lane.
- Link. The working connection between two ports. A link can be up, or it can be down.
- Subnet. One InfiniBand network. A subnet has one Subnet Manager that controls it.
- Subnet Manager, or SM. The control program that finds every port, gives each port an address, and loads the switch routing tables. OpenSM and UFM are common examples.
- LID, or Local Identifier. A 16-bit address that the Subnet Manager gives to each port inside one subnet. It is like a temporary house number. It can change when the fabric is swept again.
- GUID, or Global Unique Identifier. A permanent 64-bit identity that the hardware carries from the factory. It is like a serial number.
- GID, or Global Identifier. A 128-bit address. It is used when traffic must cross between subnets, and it works in the same way as an IPv6 address.
- Queue Pair, or QP. A connection object on an HCA. A program creates a QP before it can send or receive data.
- Partition Key, or P_Key. A tag that puts ports into a group. Two ports can talk only when their keys match in the right way.
- Virtual Lane, or VL. A separate logical lane inside one physical link. Traffic classes use different virtual lanes, so one busy class does not block the others.
- Credit. Permission to send a packet. A receiver gives credits to a sender when it has room in its buffer.

A tiny example: a node has one HCA with a green link light. Its port shows `LinkUp`, but it has no LID yet. The Subnet Manager has not finished the sweep. The link light is green, but the port cannot carry a job. This is the most common surprise in InfiniBand work, and the rest of the part explains why.

In this part you learn how the physical layer works, how each port gets its address, and how the fabric decides which traffic can move. Each section ends with the signs that tell you where a fault sits.

### 2. Physical layer generations, lane widths, encoding, and port state machines

### 2.2 Physical state versus logical link-layer port state machine

![InfiniBand: link states and checks](/img/tr/gpu-11/01-ib-link-states.jpg)

*Figure 6.27.1. InfiniBand port states, subnet manager, key commands, error counters and common failures.*

A common trap starts with a solid green link light. Picture a technician walking a row of racks. The technician sees the green light on a switch port and assumes the server is ready for jobs. On InfiniBand, though, a green light only means the physical transceivers have locked onto each other's signal. A transceiver is the small module that turns electrical signals into light, or back again. If the logical link state has not reached the active stage, every application Queue Pair on that port fails to send data.

A green light is still useful. It tells you the cable and the transceivers work at the physical layer. The mistake is treating it as the whole story. Treat the light as the first of several checks. The logical state, the Base LID and the lane width are the rest of the checks.

Every InfiniBand port runs two separate state machines. A state machine is a fixed set of states that a device moves through in order. You must check both together in `ibstat` and `ibstatus`. The physical state machine handles lane training on the wire. It moves from polling through configuration to link up. The logical state machine handles Subnet Manager admission. It moves from down to initialize, then to armed, and finally to active. The two machines advance one after the other, so a port can be physically up and logically stuck.

The two state machines also set the order of recovery steps. After a cable is reseated, the physical layer retrains first. Only then can the Subnet Manager bring the logical state up. If you check the logical state too early, it still looks broken, and that result says nothing about whether the repair worked.

| State machine | State name and numeric code | Traffic permitted | Operational transition rule |
|---|---|---|---|
| Physical (`phys state`) | `Disabled` | None | Port is administratively shut down. |
| Physical (`phys state`) | `Polling` | Training sequences | Initial power-on state, searching for a remote link partner. |
| Physical (`phys state`) | `Configuration` | Negotiation frames | Link partner detected. Ports negotiate speed and lane width (`1x`, `2x`, `4x`, `12x`). |
| Physical (`phys state`) | `LinkUp` (`5: LinkUp`) | Wire symbols | Physical layer is up, and symbols can cross the medium. |
| Physical (`phys state`) | `Recovery` | Retraining symbols | Link lost synchronization and is attempting hardware recovery. The `Link Error Recovery Counter` increments. |
| Logical (`State`) | `Down` (`1`) | None | Physical layer is not yet `LinkUp`. No packets can be sent. |
| Logical (`State`) | `Initialize` or `Initializing` (`2`) | VL15 SMPs only | Entered as soon as the physical state reaches `LinkUp`. Application Queue Pairs cannot send data. |
| Logical (`State`) | `Armed` (`3`) | VL15 SMPs only | Subnet Manager assigned the `Base LID` and P_Key tables, but full forwarding is not yet enabled. |
| Logical (`State`) | `Active` (`4: ACTIVE`) | All data (VL0 to VL14) and VL15 | Subnet Manager finished programming the switch Linear Forwarding Tables. RDMA verbs and IPoIB can flow. |

As you read the table, remember that application data moves only after the logical state reaches active. Before that point, only VL15 management packets pass. The Subnet Manager needs that window to hand out addresses and tables. When a port looks healthy, read both state machines before you trust it.

---

### 3. Component identification, addressing, and partitioning

InfiniBand uses five distinct identifiers. Each one covers a different job: hardware identity, switch forwarding inside a subnet, routing between subnets, bootstrap discovery, and multi-tenant isolation. Think of them as five kinds of address. One is a name stamped on the box. One is a street number inside a single city. One is a postal route between cities. Another is a way to knock on a door nobody has labeled yet. The last is a locked gate for each tenant. Confuse them, and you get broken inventory databases and silent connection failures.

Mixing these identifiers in code is a common source of bugs. A script that reads a LID where it should read a GUID works on the day it is written, and then fails after the next sweep. Name the variables for the identifier they hold. Keep the types distinct in any inventory tool you write.

```mermaid
flowchart LR
    subgraph PortID["HCA Physical Port Identities"]
        GUID["64-bit PortGUID<br/>0x08c0eb0300f1a2c3"]
        LID["16-bit Base LID: 12<br/>LMC=2 -> LIDs 12..15"]
        GID0["128-bit GID 0<br/>fe80::08c0:eb03:00f1:a2c3"]
        PKEY["16-bit P_Key Table<br/>0xffff, 0x8021"]
    end
    SA["Subnet Admin: SA<br/>Path Record Query"]
    QP["Connected QP: RTR to RTS<br/>MTU 4096, SL, Rate, R_Key"]
    GUID -->|"Lower 64 bits"| GID0
    LID --> SA
    GID0 --> SA
    PKEY --> SA
    SA -->|"Validated Path Record"| QP
```

The table gives each identifier its bit width, its owner, and its role in an AI fabric. Bit width tells you how many values the field can hold. The owner tells you who is allowed to change it. Read the mutability column with care, because it decides which identifiers are safe to store in a database. Mutable means the value can change at runtime.

Mutability is the column that causes the most trouble in practice. A value that the Subnet Manager can change belongs in a runtime view, not in a permanent record. Keep permanent records to the values that the hardware owns. Treat everything the Subnet Manager assigns as a cache that may need refreshing.

| Identifier or attribute | Bit width | Assigned by | Mutability and scope | Operational role in AI fabrics |
|---|---:|---|---|---|
| NodeGUID, PortGUID, SystemImage GUID | `64` bits | Hardware manufacturer, in firmware | Persistent across reboots and SM sweeps. Global hardware identity. | Anchor your CMDB and inventory on PortGUID. Every HCA has `1` NodeGUID and `1` PortGUID per port. A switch has `1` NodeGUID and uses the same PortGUID across all switch ports. SystemImage GUID groups the switch chips inside one modular chassis. Multiple HCAs in one server have distinct SystemImage GUIDs, because each runs independent firmware. |
| Local Identifier (LID) | `16` bits (`0..65,535`) | Subnet Manager, at sweep time | Mutable runtime state. Unique within one subnet. | Used in the `8`-byte Local Route Header (`S-LID` and `D-LID`) as the lookup key in switch forwarding tables. Each HCA end port, and each switch as a whole (Port `0`), receives at least one LID. |
| LID Mask Control (LMC) | `3` bits (`LMC` `0..7`, giving `2^LMC` LIDs) | Subnet Manager | Mutable runtime policy. Intra-subnet only. | Assigns 2 to the power of LMC consecutive LIDs (from `Base LID` to `Base LID + 2^LMC - 1`) to one port. The lower LMC bits of `Base LID` must be `0`. Switches can then spread traffic across 2 to the power of LMC parallel paths. |
| Global Identifier (GID) | `128` bits (IPv6 format) | A `64`-bit prefix from the SM, plus the `64`-bit PortGUID | Depends on context (`show_gids` index `0..N`). Works within and between subnets. | Placed in the `40`-byte Global Routing Header for routing between subnets, and used by RoCEv2 and container setups. The default prefix `0xFE80::/64` is link-local. `0xFEC0::/64` is site-local. `0xFF00::/8` is multicast. |
| Directed Route (SMP) | Hop list (`hop_count`, `hop_pointer`, and the `D` bit) | Subnet Manager, on VL15 | Used for bootstrap and diagnostics. `LID = 0xFFFF` is permissive. | Lists the exact switch egress port numbers before LIDs or forwarding tables exist. `D=0` outbound records the `return_path`. `D=1` returns the response. |
| Partition Key (P_Key) | `16` bits (`15`-bit ID plus `1`-bit membership) | Subnet or Partition Manager | Policy-driven logical isolation across a shared fabric. | Enforces tenant and job partition membership in hardware, in the BTH (Base Transport Header). Bit `15` (`0x8000`) is `1` for Full members (`0xffff`, `0x8021`) and `0` for Limited members (`0x7fff`, `0x0021`). |

The PortGUID is the identifier to anchor on, because it survives reboots and sweeps. The LID is assigned at sweep time and can change, as the next subsection shows. Anchor your records on the thing that does not move.

A PortGUID-keyed inventory also makes hardware swaps easier to trace. When a card is replaced, its new PortGUID appears in the record, and the old one is retired with a note. The history of the slot stays readable, and the next person can see exactly what changed.

### 5. Verbs execution model, IP over InfiniBand, storage transports, and alternatives

### Commands and configurations that matter

Every command in this section is marked `(untested here)`. The commands show a standard production workflow on Linux hosts that run `rdma-core` and NVIDIA Base Command Manager. Read each one before you run it, because some commands change persistent state.

#### 1. Local HCA and port state inspection: `ibstat`, `ibstatus`, and `ibdev2netdev` `(untested here)`

When a node drops out of a job, the LID values can mislead you. `ibstat` prints the Base LID and SM LID in decimal, while `ibstatus` prints the same numbers in hexadecimal. Check both the physical link state and the logical port state every time. Then run `ibdev2netdev` to see which RDMA adapter maps to `eth0` and which maps to `ib0`. Run `ofed_info -s` to check the installed OFED version before you compare anything else.

A dropped node often leaves a trail across several tools. The LID changes in one tool, the GUID stays the same in another, and the hostname comes from the Subnet Manager's database. Follow the GUID from start to finish. It is the one identifier that does not change during the incident.

```text
# (untested here) — Decimal vs hexadecimal LID equivalents on dual-port MT4113 (Connect-IB, 56 Gb/sec 4X FDR):
# Port 1: Base lid 913 == 0x391, SM lid 43 == 0x2b
# Port 2: Base lid 1361 == 0x551, SM lid 698 == 0x2ba
$ ibstat
CA 'mlx5_0'
    CA type: MT4113
    Number of ports: 2
    Firmware version: 10.12.1100
    Hardware version: 0
    Node GUID: 0x00123456000073f0
    System image GUID: 0x00123456000073f0
    Port 1:
        State: Active
        Physical state: LinkUp
        Rate: 56
        Base lid: 913
        LMC: 0
        SM lid: 43
        Capability mask: 0x26516848
        Port GUID: 0x00123456000073f0
        Link layer: InfiniBand
    Port 2:
        State: Active
        Physical state: LinkUp
        Rate: 56
        Base lid: 1361
        LMC: 0
        SM lid: 698
        Capability mask: 0x26516848
        Port GUID: 0x00265802000073f8
        Link layer: InfiniBand

$ ibstatus
InfiniBand device 'mlx5_0' port 1 status:
    default gid:     fe90:0000:0000:0000:0000:0026:5802:0000:73f0
    base lid:        0x391
    sm lid:          0x2b
    state:           4: ACTIVE
    phys state:      5: LinkUp
    rate:            56 Gb/sec (4X FDR)
    link_layer:      InfiniBand

InfiniBand device 'mlx5_0' port 2 status:
    default gid:     fea0:0000:0000:0000:0000:0012:3456:0000:73f8
    base lid:        0x551
    sm lid:          0x2ba
    state:           4: ACTIVE
    phys state:      5: LinkUp
    rate:            56 Gb/sec (4X FDR)
    link_layer:      InfiniBand

$ ibdev2netdev
mlx5_0 port 1 ==> eth0 (Up)
mlx5_1 port 1 ==> ib0 (Up)
```

Compare the two outputs. Port 1 reads 913 in one tool and 0x391 in the other. Both mean the same LID. Converting between the two number bases is a habit worth building early.

Converting between decimal and hexadecimal is a small skill with a large payoff. Write both forms in your notes whenever you record a LID. A log line in one base and a tool output in the other will then match on sight, and you will not waste time on a false mismatch.

#### 2. Node and Subnet Administration queries: `smpquery`, `saquery`, `ibping`, `ibnetdiscover`, and `ibdiagnet` `(untested here)`

A switch counter alert gives you a numeric LID. You need to map that temporary LID back to a server hostname and a persistent hardware GUID. You also need to know whether the Subnet Manager's cached database still matches the live hardware on the wire.

Start with `smpquery`. It sends a direct management packet on Virtual Lane fifteen to the node itself. Next, compare its answer with `saquery`. That tool reads the Subnet Manager's Subnet Administration database. If `smpquery` succeeds while `saquery` returns a stale hostname or times out, the Subnet Manager is stalled or out of sync with the fabric.

The order of the three checks matters. A direct query tells you whether the node answers at all. The database query tells you whether the Subnet Manager knows about it. The topology scan tells you whether the whole fabric agrees. Running them in that order separates a dead node from a stale database.

The commands below resolve one LID, then test the management layer and the full topology. Run them in that order, so that each result narrows the next question.

```text
# (untested here) — Use -C <ca_name> -P <port_num> (ports start at 1) to select local HCA port
# Resolving LID 914 (0x392) to hostname n51001 HCA-1 and GUID 0x0012345600003740 (partition_cap 0x80 = 128, device_id 0x1011 = 4113):
$ smpquery nodedesc 914
Node Description:....................n51001 HCA-1

$ saquery 914
NodeRecord dump:
    lid.....................914
    reserved................0x0
    base_version............0x1
    class_version...........0x1
    node_type...............Channel Adapter
    num_ports...............2
    sys_guid................0x0012345600003740
    node_guid...............0x0012345600003740
    port_guid...............0x0012345600003740
    partition_cap...........0x80
    device_id...............0x1011
    revision................0x0
    port_num................1
    vendor_id...............0x2C9
    NodeDescription.........n51001 HCA-1

# Test IB management-layer connectivity between two ports (requires server on remote LID 123):
$ ibping -S                 # Run on target node (LID 123)
$ ibping -C mlx5_0 -P 1 123 # Run on source node

# Full-fabric topology discovery, inventory, and health audit:
$ ibswitches
$ ibnodes
$ iblinkinfo
$ ibnetdiscover > /tmp/ibnetdiscover.topology
$ ibdiagnet -o /tmp/ibdiagnet_out
```

Run the discovery commands at the end, when you need the full topology and not a single port. They read the whole fabric, so they are heavier than the single-port checks above them.

#### 3. Physical counters, `PortXmitWait`, and optical transceiver DOM: `perfquery`, `ibqueryerrors`, and `mlxlink` `(untested here)`

During a live slowdown, it is tempting to clear the error counters with `perfquery -R` or `ibqueryerrors -k`. Do not do that. A reset wipes out the historical baseline and blinds every other engineer who is investigating the outage. Query the cumulative counters without resetting them. Inspect optical transceiver diagnostics with `mlxlink`. DOM stands for digital optical monitoring. It is the sensor data that a transceiver reports about its own temperature, voltage, and light levels.

Good incident notes make the next investigation shorter. Record the time, the command, the output and the node name for each reading. A set of dated readings lets the next engineer compute the same changes without repeating the work.

From one management node, `perfquery` reads 64-bit port counters from any LID or GUID in the subnet. Then `mlxlink` shows you the per-lane bit error rates, the clock and data recovery lock, the module temperature, the supply voltage, the laser bias current and the optical power levels. Those readings tell you whether a port is failing because of its optics, its cable or its lanes.

```text
# (untested here)
$ perfquery -a 123
$ perfquery -x -G 0x00123456000073f0
$ ibqueryerrors

# Inspect physical BER counters (-c) and optical transceiver module DOM (-m) with mlxlink (--json for scripts):
$ mlxlink -d mlx5_1 -c -m
Operational Info
----------------
State                           : Active
Physical state                  : LinkUp
Speed                           : IB-EDR
Width                           : 4x
FEC                             : No FEC
Loopback Mode                   : No Loopback
Auto Negotiation                : ON

Supported Info
--------------
Enabled Link Speed              : 0x0000003f (EDR,FDR,FDR10,QDR,DDR,SDR)
Supported Cable Speed           : 0x0000003f (EDR,FDR,FDR10,QDR,DDR,SDR)

Troubleshooting Info
--------------------
Status Opcode                   : 0
Group Opcode                    : N/A
Recommendation                  : No issue was observed.

Physical Counters and BER Info
------------------------------
Time Since Last Clear [Min]     : 12824.8
Effective Physical Errors       : 0
Effective Physical BER          : 15E-255
Raw Physical BER                : 15E-255
Raw Physical Errors Per Lane    : 0,0,0,0
Link Down Counter               : 0
Link Error Recovery Counter     : 0

Module Info
-----------
Identifier                      : QSFP+
Cable Technology                : 850 nm VCSEL
Cable Type                      : Active cable (active copper / optics)
Vendor Name                     : Mellanox
Vendor Part Number              : MFXXXXX-EXXX
Vendor Serial Number            : MT2135FT12345
Rev                             : B2
Wavelength [nm]                 : 850
Transfer Distance [m]           : 10
Digital Diagnostic Monitoring   : Yes
Power Class                     : 2.5 W max
CDR RX                          : ON,ON,ON,ON
CDR TX                          : ON,ON,ON,ON
Temperature [C]                 : 38 [-10..80]
Voltage [mV]                    : 3255.2 [3100..3500]
Bias Current [mA]               : 6.750,6.750,6.750,6.750 [5.492..8.5]
Rx Power Current [dBm]          : 0,0,0,0 [-14..6]
Tx Power Current [dBm]          : 0,0,0,0 [-12..6]
```

The `Raw Physical Errors Per Lane` line and the `Rx Power Current [dBm]` line are the ones the failure section below uses to find a dead lane. Read them on both ends of a suspect cable before you replace anything.

### How it fails

When an InfiniBand job hangs or runs slowly, start at the bottom and work upward. Walk the seven-layer diagnostic ladder. The layers, from the bottom, are hardware inventory and physical link state, Subnet Manager LID assignment, P_Key and GID routing, host verbs, GPU locality, and application collectives. Stop at the first layer that differs from its baseline. A layer that matches its baseline is cleared, so you do not need to check it again during this incident.

The ladder is also a way to explain an incident to others. Naming the layer where the difference began turns a vague report into a specific finding. It also tells the owner of that layer what to fix first.

The table lists six failure modes. Each row gives the symptom you will see, the root cause, and the fix. Match the symptom to a row before you change any setting.

| Failure mode | Exact CLI symptom and telemetry signature | Root cause | Production resolution |
|---|---|---|---|
| 1. Green LED, dead port (`LinkUp` and `Initializing`, `Base lid: 0`) | `ibstat mlx5_2` shows `Physical state: LinkUp` and `Rate: 400`. The LEDs are green, yet `State: Initializing`, `Base lid: 0`, and `SM lid: 0`. Jobs hang at init. | Physical lane training succeeded, but the Subnet Manager (OpenSM or UFM) is down, unreachable on VL15, stuck in a slow sweep because of a bad fabric cable, or rejecting the port through topology policy. | Run `sminfo` to confirm exactly one active master SM (`SMINFO_MASTER`). Inspect the SM sweep logs and run `ibdiagnet`. Confirm the port moves to `State: Active` with a non-zero `Base lid`. |
| 2. Silent lane-width degradation (`Active` at one quarter of the rate) | `ibstat mlx5_0` reports `State: Active` and `Physical state: LinkUp`, so basic up and down checks pass. But `Rate: 100` appears instead of `Rate: 400` on an NDR port. Collectives that touch that rack run at `25%` speed. | Only one of the four parallel lanes (`1x` instead of `4x`) passed link training. The cause is a dirty optical ferrule, a bent QSFP or OSFP pin, or a marginal transceiver. | Run `iblinkinfo` and `mlxlink -d mlx5_0 -c -m`. Read `Raw Physical Errors Per Lane` and `Rx Power Current [dBm]` to find the dead lane. Clean or reseat the cable, or replace it, one end at a time. |
| 3. Lossless credit backpressure (`PortXmitWait` spike with zero drops) | All ports show `Active` at `400G`, with `SymbolErrorCounter = 0` and `LinkDownedCounter = 0`. Yet the `ib_write_bw` average drops `39.69%` (`398.71` to `241.06 Gbps`). `perfquery <sw-lid> 3` shows `PortXmitWait: 184320`, against `41` on port `7`. | A slow downstream receiver, an `N:1` collective incast, or storage traffic that shares the same SL-to-VL mapping used up the downstream `64`-byte CBFC credits. That created a head-of-line blocking tree. | Trace the high `PortXmitWait` downstream, in the direction of egress traffic, to find the root bottleneck. The root is where `PortXmitWait` is low (`0`). Put storage and training on separate SLs and VLs, and verify that routing is balanced. |
| 4. P_Key partition or limited-membership mismatch | Both ports are `Active` (`LID 12` and `LID 87`). `ibping` and management queries work on `PKey[0]: 0xffff`, but application QPs time out silently. `smpquery pkeys` shows `0x8021` against `0x8035`, or both nodes show `0x0021`. | Either the 15-bit partition IDs differ (`0x0021` is not `0x0035`), or both nodes lack the `0x8000` full-membership bit. A `0x0021` limited-to-limited pair is dropped by hardware, while full-member head nodes still reach both. | Diff `smpquery pkeys -C mlx5_0 -P 1 <lid>` against the intended `partitions.conf` policy. Make sure peer compute nodes have the `0x8000` full-member bit (`0x8021`). Then trigger an SM resweep. |
| 5. GID index drift and mutable LID inventory corruption | After a reboot or firmware update, an operations script maps `LID 12` to the wrong server. Or a workload that hardcodes `-g 3` (GID index `3`) works on half the cluster and fails with path or RTR errors on the rest. | LIDs are mutable runtime addresses that the SM reassigns. The `show_gids` table order (`v1` or `v2`, `fe80::` against IPv4-mapped `::ffff:0a01:0203`) shifts with IPoIB, virtual functions, or boot order. | Key the CMDB inventory strictly on the persistent 64-bit PortGUID. Look up the LID dynamically with `saquery` or `smpquery`. Select GIDs by their value and subnet policy, not by a blind index. |
| 6. Queue Pair RTR rejection and `IBV_WC_WR_FLUSH_ERR` cascades | Application logs show hundreds of `IBV_WC_WR_FLUSH_ERR` completions (`wr_id=1044..1046`), or startup fails with `Failed to modify QP to RTR`. | `Failed to modify QP to RTR` happens when the requested path MTU (`4096`) is larger than the port's `active_mtu` (`2048`), or when the PSN, QPN or SL does not match. Flush errors are secondary noise. One primary error (`wr_id=1043` with `IBV_WC_RETRY_EXC_ERR`, `vendor_err=0x81`) moves the QP to `ERR`. | Find and diagnose the first non-SUCCESS CQE first. For `wr_id=1043`, check for a remote process crash, an empty receive queue (RNR), or a broken path. Ignore the later `WR_FLUSH_ERR` entries. |

If you see a symptom in the table, match the row before you change any setting. Flush errors look urgent, but they are secondary noise that follows one primary failure. When you see a cascade like row 6, find the first non-SUCCESS completion and check the layer it points to.

Write down the matched row, the command you ran, and the output you saw before you change any setting. That short note turns a fix into a record. It also helps the next engineer decide whether the same row applies to a new incident.

The table covers the main cases. Four more failure patterns come up often, and the table above does not list them.

- Seven. Single Subnet Manager with no standby. One SM restart or crash stops every new port from reaching `Active`. Ports that are already active keep working for a while. The symptom appears only when a new port or a rebooted node tries to join.
- Eight. Connected mode turned on for every node. Queue Pair memory grows with the square of the node count. Jobs then run out of memory at scale, even when a small test ran well.
- Nine. Reading the Ethernet MAC view of `ib0`. A 20-byte IPoIB hardware address looks cut short in old tools. Engineers then suspect a bad link. The address is fine.
- Ten. Storage and training on one Service Level. A checkpoint burst fills the shared Virtual Lane credits. Collective traffic then stalls, and no packets are dropped.

---

### Common mistakes (part 6.27)

1. Treating an active port or a green cable light as proof that the link is healthy. A physical link that is up only proves that the electrical signal has locked. The port may still sit in the initializing state with a Base LID of zero. A logical state can also read active while a four-lane NDR port silently trains down to one lane at 100 gigabits per second. Check the physical state, the logical state, the negotiated rate, the lane width and the error-counter trends together.
2. Keying inventory or alerts on LIDs instead of PortGUIDs. This causes trouble after the first renumbering. LIDs are runtime forwarding addresses owned by the Subnet Manager. An SM restart, a cable swap or an LMC change can renumber LIDs across the subnet. Anchor the inventory on the persistent hardware PortGUID instead.
3. Hardcoding a GID table index across mixed or containerized nodes. This breaks in ways that are hard to spot. GID table indices depend on IPoIB, SR-IOV virtual functions and interface bring-up order. Select the GID by verified address context or subnet prefix, not by a blind integer index.
4. Forgetting the high membership bit in a 16-bit P_Key. Two compute nodes configured as limited members can still reach a full-member management or storage node. That hides the bug during basic health checks, while every compute-to-compute RDMA collective stays blocked.
5. Clearing fabric counters during an active incident. This destroys evidence. Resetting with `perfquery -R` removes the baseline you need to compute rate-of-change deltas. It also blinds other engineers and monitoring collectors that are investigating the same outage.
6. Chasing hundreds of flush completions instead of the first failing CQE. Once a Queue Pair hits a single transport failure, such as `IBV_WC_RETRY_EXC_ERR`, it moves to the error state. It then flushes every later queued Work Request with `IBV_WC_WR_FLUSH_ERR`. Only the first non-success CQE points to the root cause.

If you see one of these symptoms in production, check the failure table above first. Most of these mistakes show up as one of its failure modes.

---

### Checkpoint questions (part 6.27)

<details>
<summary>**1. Why does network tail latency and jitter matter more for distributed AI training than average throughput?**</summary>

Collectives such as AllReduce, AllGather and ReduceScatter make every rank wait at each step barrier. No rank can move on until the slowest transfer finishes. One delayed path, or one short credit stall, therefore holds back the whole GPU group.
</details>

<details>
<summary>**3. What is the difference between Physical state LinkUp and logical State Active in ibstat?**</summary>

`LinkUp` in physical state means the lanes finished electrical or optical training, passing through polling, configuration and link up. `Active` in logical state means the Subnet Manager has discovered the port, assigned a Base LID, programmed the switch forwarding tables and enabled data traffic. The logical state moves through down, initialize, armed and active on the way. In the initialize state, only VL15 SMPs can pass.
</details>

<details>
<summary>**4. How do NodeGUID, PortGUID, and SystemImage GUID differ across HCAs and switches?**</summary>

All three are 64-bit identifiers that the manufacturer assigns. Every HCA has one NodeGUID. It also has a distinct PortGUID for each physical port, and a SystemImage GUID for each independent adapter firmware instance. A switch has one NodeGUID and uses the same PortGUID on all its switch ports, managed through virtual Port 0. In a modular director chassis, every elementary switch chip shares one SystemImage GUID.
</details>

<details>
<summary>**5. How is the 16-bit LID space partitioned, and why is a single InfiniBand subnet limited to 49,151 unicast devices?**</summary>

The LID space splits into four regions, shown below.

```text
0x0000 (0)                  : Reserved
0x0001..0xBFFF (1..49,151)  : Unicast LIDs (2^15 + 2^14 - 1 = 32,768 + 16,383 = 49,151 ports/switches, ~48,000 end nodes)
0xC000..0xFFFE (49,152..65,534): Multicast LIDs (16,383 groups)
0xFFFF (65,535)             : Permissive LID for directed-route SMPs
```
</details>

<details>
<summary>**16. In a Completion Queue poll showing wr_id 1042 SUCCESS, wr_id 1043 RETRY_EXC_ERR, and wr_id 1044..1046 WR_FLUSH_ERR, which entry is the root cause?**</summary>

The root cause is Work Request `wr_id=1043`, which returned `IBV_WC_RETRY_EXC_ERR`. The HCA used up its transport retry limit while it waited for an acknowledgment from the remote peer. Once that request fails, the Queue Pair moves to the error state. It then flushes every later queued Work Request with `IBV_WC_WR_FLUSH_ERR`.
</details>

<details>
<summary>**17. What is the difference between smpquery and saquery, and what does a discrepancy between them prove?**</summary>

`smpquery` sends a direct VL15 Subnet Management Packet to the target node, so the answer comes live from the node's own HCA. `saquery` reads the cached Subnet Administration database on the Subnet Manager. If `smpquery` succeeds while `saquery` fails or returns different node records, the Subnet Manager is stalled, unreachable or holding stale sweep data.
</details>

<details>
<summary>**18. How do you distinguish a physical layer or cable error from lossless credit backpressure using perfquery and mlxlink?**</summary>

A physical or cable fault shows rising symbol error, link down or link recovery counters in `perfquery`. It also shows high raw BER or out-of-spec optical power in `mlxlink`. Credit backpressure looks different. Symbol errors stay at zero, while `perfquery` reports a large `PortXmitWait` delta. That delta shows the port waited for downstream 64-byte CBFC credits.
</details>

<details>
<summary>**19. In ibstat vs ibstatus, why does Port 1 show Base lid 913 and SM lid 43 in ibstat but 0x391 and 0x2b in ibstatus?**</summary>

The two tools print the same numbers in different bases.

```text
They are the exact same numbers printed in different bases:
Port 1 : Base lid 913 (decimal in ibstat) == 0x391 (hex in ibstatus) | SM lid 43  == 0x2b
Port 2 : Base lid 1361 (decimal in ibstat) == 0x551 (hex in ibstatus) | SM lid 698 == 0x2ba
```
</details>

---

## 6.28 InfiniBand diagnostics, UFM and operations

![InfiniBand diagnostics and UFM](/img/tr/gpu-11/11-ib-diagnostics-ufm.jpg)

*Figure 6.28.1. Seven-gate InfiniBand method with tools, counter trends and UFM.*

### Basics before you start

In simple words, this part teaches you how to find out whether an InfiniBand fabric is healthy, and how to prove where a problem sits. A fabric is the whole network made of adapters, cables, switches and the software that controls them. Diagnosis means reading the fabric's own records, called counters and states, and comparing them with a healthy baseline.

Some terms come up often in this part.

- Counter. A number that the hardware keeps for one event type, such as a symbol error. Counters only go up until someone clears them.
- Symbol error. A bit-level error on a lane. A small number is normal. A fast-rising number is a warning.
- Link down counter. A count of how many times a link dropped.
- Link error recovery counter. A count of how many times a link tried to retrain itself after a fault.
- PortXmitWait. A counter that grows each time a port wants to send and must wait for credits.
- Baseline. A record of healthy values, taken while the fabric was working well. You compare every later reading with it.
- Bit error rate, or BER. The share of bits that arrive damaged. A rising BER means the signal path is getting worse.
- Forward error correction, or FEC. Extra coding that repairs small bit errors before the software sees them.
- Optical transceiver. The small module that turns electrical signals into light and back again. Its digital optical monitoring, or DOM, data includes temperature, voltage, bias current and optical power.
- Unified Fabric Manager, or UFM. NVIDIA's central software for managing, monitoring and alerting on an InfiniBand fabric.
- Mellanox Firmware Tools, or MFT. A set of tools that talk to the adapter firmware. Its `mst` and `mlxlink` commands are used in this part.

A tiny example: a port shows `State: Active` today. But its `SymbolErrorCounter` rose from 4 to 890 in four days. The port is up, but it is getting worse. Only the counter trend shows that.

In this part you learn to check the fabric from the bottom up, to read counters as trends and not as totals, and to use UFM for central alarms. You also learn the order of steps that keeps the evidence safe during an incident.

### 1. InfiniBand observability layers: state, counters, rates, and inventory context

Think of a fabric as a stack of layers, where each layer depends on the one below it. A problem in a lower layer can look like a problem in a higher one. This section explains how to walk that stack from the bottom. It shows how to read the data each layer gives you, and why identifiers matter as much as the numbers themselves.

### 2. The complete InfiniBand diagnostic toolkit (`OFED`, `rdma-core`, and `MFT`)

During a live outage, the wrong diagnostic tool can stall the management plane, or erase the evidence you need. Picture a technician who runs a reset command on a switch port to clear a noisy counter, and then finds that the evidence of the earlier fault is gone. Some utilities read local kernel files in microseconds. Others crawl the whole subnet over the management Virtual Lane. Two utilities can change live port states or non-volatile adapter firmware. Call one of them carelessly, and it can trigger a fabric-wide rerouting sweep. Learn the mechanism and the safety profile of all 27 core utilities, and you can inspect any layer without causing harm.

### 3. Deep counter semantics (`perfquery`, `ibqueryerrors`) and optical and SERDES telemetry (`mlxlink`, `ibdiagnet`)

When a distributed training job slows down, you need to know quickly whether the bottleneck is a bad optical cable, a routing black hole, or lossless credit congestion. Each of those three causes leaves a different trace in the counters. Each trace points to a different fix. This section explains how to read the counters that matter, how to read the optical and SERDES telemetry, and how to run one audit across the whole subnet. SERDES is the serializer and deserializer circuit that turns parallel data into a serial lane and back.

Rising error counters point to hardware. Rising wait counters, with clean error counters, point to congestion.

### 3.3 `ibdiagnet`: multi-stage fabric-wide auditing

Checking ports one at a time, with `perfquery` and `mlxlink`, is too slow after a maintenance window. Picture a cluster with several hundred ports, where a technician has just finished a day of cable moves. You want one command that sweeps every switch and adapter. It should check link widths, measure counter changes across a timed pause, and audit routing tables for credit loops. NVIDIA's `ibdiagnet` runs that full multi-stage check from a management or UFM host. It writes structured, machine-readable reports to `/var/tmp/ibdiagnet2/`. A stage is one pass of the audit. The stages run in order, so the first one that fails tells you where to look.

| `ibdiagnet` stage | What it audits across the subnet | Key output file in `/var/tmp/ibdiagnet2/` | Failure signature |
|---|---|---|---|
| 1. Discovery and duplicate GUIDs | Crawls all switches and HCAs with `VL15` `SMP`s, and verifies that each `64`-bit `NodeGUID` and `PortGUID` is unique | `ibdiagnet2.log`, `ibdiagnet2.db_csv`, `ibdiagnet2.lst` | An unreachable switch ASIC, or a duplicate hardware GUID on the subnet |
| 2. Links and speed or width check | Compares negotiated speed and lane width (`4x` or `1x`) against `Enabled Link Speed` and `Supported Cable Speed` | `ibdiagnet2.lst`, `ibdiagnet2.log` | A port that trained at `1x` width, or at a lower speed generation, after cable maintenance |
| 3. Subnet Manager check | Verifies that exactly one authoritative `SMINFO_MASTER` (`state 3`) exists, and that standby SMs respond | `ibdiagnet2.sm` | A missing master SM, a split-brain election, or an unresponsive standby SM |
| 4. Performance Manager (PM) sweep | Samples all `PMA` port counters, sleeps for `--pm_pause_time 30` seconds, samples again, and computes the changes | `ibdiagnet2.pm`, `ibdiagnet2.mlnx_cntrs` | Any port whose error or discard counters went up during the pause |
| 5. BER validation (`--ber_test`) | Checks the pre-FEC and effective SERDES bit error rates against generation thresholds (`10^-12` or `10^-15`) | `ibdiagnet2.log`, `ibdiagnet2.db_csv` | A marginal optical transceiver or DAC cable that exceeds the BER threshold |
| 6. Routing, credit loops and SHARP | Audits every switch LFT and MFT for unreachable LIDs, routing loops, credit dependency cycles, and SHARP trees | `ibdiagnet2.fdbs` | A deadlocked routing cycle, a missing `DLID` entry, or a broken SHARP aggregation tree |

Note which stage fails first, because that is where your investigation starts.

A stage that fails after an earlier one may only repeat the same problem. The first failure is the one to chase. Once it is fixed, rerun the audit, because the later stages often clear on their own when the first problem is gone. A failure in the discovery stage means the audit cannot see the subnet at all, so the later stages would only repeat the problem. Start at the earliest failing stage, and move down the list only once it passes.

---

### 4. NVIDIA Unified Fabric Manager (UFM) architecture and production operations

A cluster of this size needs more than a set of command-line tools. Someone has to watch the counters all day, keep a standby ready, and tie the fabric to the scheduler. This section explains how NVIDIA Unified Fabric Manager fits around the Subnet Manager and the CLI tools. It also explains how the high-availability and cluster-manager parts work together.

### 4.1 How UFM relates to OpenSM and the CLI tools: Enterprise, Telemetry, and Cyber-AI

Many people assume that NVIDIA Unified Fabric Manager replaces the Subnet Manager, along with the low-level diagnostic tools. That belief is risky. If you treat UFM as a black box and forget the command-line tools, you are helpless when the management network itself goes down. In reality, UFM is the central operations platform, built directly on top of OpenSM and the diagnostic mechanisms. OpenSM is the open-source Subnet Manager.

A helpful analogy is a hospital monitoring station. The station collects the readings, raises the alarms and keeps the records. The bedside instruments still do the measuring. A nurse who has never used the bedside instruments cannot tell when the station itself is wrong. UFM packages subnet management, high-frequency counter collection, topology-aware routing and predictive analytics into three modular tiers. Think of UFM as the control room. The command-line tools are the hand tools that the control room still depends on.

The table shows what each tier runs, what it is responsible for, and where other systems connect to it.

| UFM tier | Core engine and mechanisms | Operational responsibilities | Integration endpoints |
|---|---|---|---|
| 1. UFM Telemetry | High-frequency streaming collectors (based on `clx` or `ibdiagnet`) | Polls hardware `PMA` counters, congestion counters (`PortXmitWait`, `FECN` and `BECN`), optical `DDM` sensors (temperature, `Rx` and `Tx` dBm), and BER across thousands of ports every few seconds, without overloading `VL15` | Prometheus, InfluxDB, Grafana, and time-series storage |
| 2. UFM Enterprise | Authoritative `OpenSM` (`updn`, `ftree`, `ar_ftree`, `dor`, `dfsssp`), plus the `SHARP` Aggregation Manager (`AM`) | Supervises the Subnet Manager and the switch-offloaded collective reductions. Joins counter changes with the physical rack, rail and cable BOM, and with Slurm or Kubernetes job placement. Enforces `Unhealthy Ports Policy` isolation. | WebUI and REST API (`/ufmRest/resources/systems`, `/ufmRest/resources/ports`, `/ufmRest/resources/pkeys`, `/ufmRest/app/events`, `/ufmRest/actions`) |
| 3. UFM Cyber-AI | Machine-learning analytics and baseline correlation engine | Ingests historical UFM Telemetry and job logs to learn cluster baselines. Predicts coming cable failures from multi-day BER, thermal and power drift. It catches the day 1 to day 4 to day 7 curve automatically, and correlates degraded jobs with spine and leaf cuts. | Automated predictive maintenance alerts and security anomaly feeds |

You can think of the three tiers as three jobs: collect the data, run the fabric, and predict failures. The first tier feeds the other two, so a broken telemetry feed also blinds the enterprise and analytics tiers. Keep that dependency in mind when a dashboard goes quiet.

A quiet dashboard can mean that the fabric is fine. It can also mean that the telemetry tier has stopped. Check the collector before you trust the silence. A short test is to look for a recent timestamp on any series, and to confirm that the timestamp moves forward.

### 5. The seven-gate bottom-up production troubleshooting method

Incidents usually arrive as complaints from the application side, and the complaint rarely names the layer that is broken. The gate method turns that complaint into an ordered list of questions. It stops at the first question that the evidence cannot answer. This section explains the method, the percentile check that goes with it, the evidence bundle you collect before any change, and the checklist that closes out a repair.

### 5.1 Stopping at the first unproven layer

InfiniBand incidents usually arrive as vague complaints from applications. A collective timed out, a rank is straggling, or training throughput dropped after switch maintenance. If you react by tuning collective environment variables, or by swapping cables at random, you can waste hours on layers above the real fault. Consider a physical link that runs at single-lane width. Every transport and collective benchmark on that path is meaningless until the link is fixed. So walk a strict seven-gate bottom-up sequence. Stop at the first gate whose evidence differs from a known-good baseline. A gate is a yes-or-no check. It either passes against the baseline, or it stops the investigation right there.

The diagram shows the order of the gates, and where each one stops the investigation.

```mermaid
flowchart TD
    S["Application Symptom<br/>(NCCL Hang / Slow Step)"] --> G1{"Gate 1: Inventory & BOM<br/>GUIDs/cables match design?"}
    G1 -->|No| Stop1["STOP at Gate 1:<br/>Fix swapped/missing cables"]
    G1 -->|Yes| G2{"Gate 2: Physical & Link<br/>LinkUp, 4x rate, 0 error delta?"}
    G2 -->|No| Stop2["STOP at Gate 2:<br/>Fix optic/cable (mlxlink/perfquery)"]
    G2 -->|Yes| G3{"Gate 3: SM Control Plane<br/>1 Master, Active, valid LID?"}
    G3 -->|No| Stop3["STOP at Gate 3:<br/>Fix UFM/OpenSM (sminfo/saquery)"]
    G3 -->|Yes| G4{"Gate 4: Route & P_Key<br/>LFT balanced, P_Keys match?"}
    G4 -->|No| Stop4["STOP at Gate 4:<br/>Fix ibroute / partitions.conf"]
    G4 -->|Yes| G5{"Gate 5: Host-Memory RDMA<br/>ib_write_bw & p99.9 lat OK?"}
    G5 -->|No| Stop5["STOP at Gate 5:<br/>Fix Verbs transport / congestion"]
    G5 -->|Yes| G6{"Gate 6: GPUDirect & NUMA<br/>Local PCIe/NUMA, GPU RDMA OK?"}
    G6 -->|No| Stop6["STOP at Gate 6:<br/>Fix numactl / nvidia-peermem"]
    G6 -->|Yes| G7["Gate 7: Collective & App<br/>Now inspect NCCL / stragglers"]
```

The table gives each gate, the layer it checks, the pass criterion, and what a failure proves.

| Gate | Layer and verification tools | Pass criterion against baseline | What failing this gate proves (STOP rule) |
|---|---|---|---|
| Gate 1: Inventory and recent change | `ibnetdiscover`, `iblinkinfo`, `ibhosts`, `ibswitches`, `ibv_devinfo -v` (`MT4129`, `fw_ver: 28.39.2048`, `node_guid: 08c0:eb03:00f1:a2c3`, `vendor_id: 0x02c9`, `vendor_part_id: 4129`, `max_qp: 262144`, `max_qp_wr: 32768`, `max_sge: 30`) | All expected HCAs, switches, firmware versions and peer switch ports match the pre-maintenance snapshot | Topology drift after maintenance, such as swapped rail cables or a missing device. Fix the wiring before you run any benchmarks. |
| Gate 2: Physical and link state | `ibstat`, `ibstatus`, `iblinkinfo`, `perfquery`, `ibqueryerrors`, `mlxlink -c -m` | `Physical state: LinkUp`, negotiated rate (`400` or `800` Gbps) and width (`4x`) match the design, and the `SymbolErrorCounter` and `LinkDownedCounter` changes are `0` | A degraded `1x` width (the degraded-width story earlier in this part), a dirty fiber (`Rx Power` outside `[-14..6 dBm]`), or a flapping link. Every layer above Gate 2 is unproven while Gate 2 fails. |
| Gate 3: Subnet Management (SM) | `sminfo`, `ibstat` (`State: Active`, `Base lid: 12`, `LMC: 0`, `SM lid: 1`, `Capability mask: 0x2651e848`, `Port GUID: 0x08c0eb0300f1a2c3`), and `smpquery nodedesc 914` against `saquery 914` | Exactly one `SMINFO_MASTER` (`state 3`, `priority 15`) with a climbing `activity count` (`184,223`). `Base lid` of `1` or more. `smpquery` matches `saquery`. | A port stuck in `State: Initializing` (`Base lid: 0`), split SM authority, or a wedged SA database. Do not touch Queue Pairs or NCCL. |
| Gate 4: Routing and partitioning | `ibroute`, `ibtracert`, `smpquery pkeys <lid> 1`, `perfquery` (`PortXmitData`, `PortXmitDiscards`) | A valid LFT entry on every hop. A compatible P_Key (`0xffff` or `0x8021`) on both endpoints. `PortXmitData` balanced across spine uplinks. | A missing route, a P_Key partition rejection (`0x8021` against `0x8035`), or static LFT concentration at `20:1` (`21,474,836,480` B and `21,489,234,432` B, against `1,073,741,824` B and `1,081,654,272` B) |
| Gate 5: Host-memory RDMA | `numactl`, `ib_write_bw --report_gbits`, `ib_write_lat` (`2` B, `1,000` iterations, with `99%` and `99.9%` percentiles), `perfquery` (`PortXmitWait`) | Host-to-host bandwidth (`397.62 Gbps` same-leaf) and `99.9%` tail latency (`1.98 µs`) match a healthy baseline from the same pair of nodes. `CQE == IBV_WC_SUCCESS`. | The fault is in the RDMA verbs transport or in fabric congestion. Examples are `PortXmitWait = 998,432` or `184,320` against `41` on `port 7`, and a leaf gradient of `340, 298, 51204, 47890, 312`. The fault sits below GPUDirect and NCCL. |
| Gate 6: GPUDirect RDMA and locality | `nvidia-smi topo -m`, `numactl --hardware`, `lspci -nn`, `perftest` with `--use_cuda` | The process and GPU are bound to the NUMA node local to the selected HCA (`NUMA 0` with `mlx5_0`). `nvidia-peermem` or `DMA-BUF` is active, without a host bounce. | A cross-socket NUMA hairpin (`NUMA node 1` bound to the `NUMA node 0` HCA), or a container that is missing `/dev/infiniband/*` |
| Gate 7: Collective and application | `nccl-tests` (`all_reduce_perf`), `NCCL_DEBUG=INFO`, UFM job-to-port correlation, rank timelines | Multi-node collective bus bandwidth scales within the baseline across `2..N` racks | Only when Gates 1 to 6 pass is the issue inside collective ring or tree scheduling. Other causes are `2:1` multi-rack oversubscription (`397.62` against `201.18 Gbps`) or a straggler rank that is not caused by the network. |

Treat every gate as a yes-or-no question. Never skip ahead when a gate fails.

A gate that fails is a stop sign. The right response is to fix that gate before you read the next one. When the team agrees on this rule in advance, the incident has a clear sequence. Nobody argues about whether the higher layers are worth checking first. Skipping ahead is the habit that turns a one-hour fix into a two-day investigation. The higher gates look interesting, and the lower gate is easy to ignore.

---

### How it fails

Each failure below has a symptom that the application team sees, a gate that proves the cause, and a fix that matches the proof. The table lists six failure modes you are likely to meet. Each row gives what you see, the gate and tool that prove the cause, and the fix. Read the table as a set of stories, where each row starts with a complaint and ends with a repair.

Each row also tells you how much evidence you need before you act. Some rows need only one counter. Others need a counter, an optical reading and a route check together. The more evidence a row asks for, the more carefully you should document the decision before the fix goes in.

| Failure mode | Observable symptom | Root-cause diagnosis (gate and tool evidence) | Production remediation |
|---|---|---|---|
| 1. The fabric failed slowly (accelerating physical BER) | Multi-day training throughput declines while every port reports `State: Active` and `LinkUp` on green dashboards | Gate 2 (`perfquery` and `mlxlink`): switch `port 12` `SymbolErrorCounter` climbs from `Day 1: 4` to `Day 4: 890` (`+886`, `295.33` per day) to `Day 7: 41,200` (`+40,310`, `13,436.67` per day, a `45.5x` acceleration). `LinkDownedCounter` goes `0`, then `3`, then `11`, and `mlxlink -m` shows `Rx Power` below `-14 dBm`. | Fence the port (`ibportstate <lid> 12 disable`). Clean or replace the transceiver or cable, using the serial number from `mlxlink -m`. Alert on counter rate and acceleration, not on a static `Active` state. |
| 2. Silent lane-width degradation (`1x` against `4x` NDR) | Distributed training step time varies by more than `20%`, or `NCCL` times out under load. `ibstat` still prints `State: Active`. | Gate 2 (`iblinkinfo`, `ibstatus` and `mlxlink`): one lane fails training after a cable replacement. The port negotiates `1x` width (`100 Gbps`) instead of `4x` (`400 Gbps`), which bottlenecks every collective that crosses that rail. | Find all ports below `4x` with `iblinkinfo` or `ibdiagnet`. Reseat or replace the damaged cable. Verify that `4x` width is restored. Alert whenever the negotiated width is below the BOM design width. |
| 3. Port stuck in `State: Initializing` (`Base lid: 0`) | The switch cage LED is solid green and shows `Physical state: LinkUp`, but the node cannot join IPoIB or `NCCL` collectives. | Gate 3 (`ibstat`, `sminfo`, and `smpquery` against `saquery`): the physical layer succeeded, but `State: Initializing` and `Base lid: 0` show that the Subnet Manager has not programmed the port. The cause is zero active masters in `sminfo`, a frozen `activity count`, or a broken VL15 path. | Check `sminfo` and the UFM or OpenSM logs. Compare `smpquery nodedesc <lid>` with `saquery <lid>` to confirm SM reachability. Then trigger a controlled sweep. |
| 4. Pure lossless congestion mistaken for a bad cable | Throughput drops under multi-job concurrency, and engineers prepare to replace a clean optical cable. | Gate 4 and Gate 5 (`perfquery`): switch `port 3` shows `PortXmitWait = 998,432` (or `184,320` against `41` on the sibling `port 7`), while `SymbolErrorCounter = 0` and `LinkDownedCounter = 0`. | Do not replace the cable. Follow the `PortXmitWait` gradient downstream to the root of the congestion tree (ports 3 and 4, at `51,204` and `47,890`). Verify `AR_group` and `ar_sl_mask`, or fix the placement of `2:1` oversubscribed jobs. |
| 5. Host RDMA passes (`ib_write_bw`), but GPU RDMA and collectives degrade | Pairwise host-memory `ib_write_bw` reaches `397.62 Gbps`, but GPU collectives run at half speed, with high CPU system time. | Gate 6 (`numactl`, `nvidia-smi topo -m`,): the process or GPU is bound to `NUMA node 1`, while `mlx5_0` is attached to `NUMA node 0`. Or `nvidia-peermem` or container access to `/dev/infiniband` is missing, which forces host-staged copies. | Pin the rank CPU, memory and GPU affinity to the HCA's local NUMA domain (`numactl --cpunodebind=0 --membind=0`). Verify `PIX` or `NODE` GPUDirect DMA-BUF registration. |
| 6. UFM or OpenSM standby failover config drift | The fabric survives a primary UFM appliance reboot, but cross-rack `AllReduce` slows down, or tenant jobs lose connectivity after the takeover. | Gate 3 and Gate 4 (`evaluate_ufm_enterprise_ha`, `sminfo`, and `ibroute`): the standby SM (`priority 8` or `14`) took over `SMINFO_MASTER` with a drifted `opensm.conf` (`minhop` instead of `ar_ftree`), or with a stale `partitions.conf` checksum. | Enforce identical SHA-256 checksums for `opensm.conf` and `partitions.conf` on both UFM HA appliances, through `DRBD` or Base Command Manager configuration overlays. Run scheduled SM failover game days. |
| 7. Reading `ibstat` alone for lane width | The team says the port is fine, because `ibstat` shows a healthy-looking rate, but a job is slow. | The bare `Rate: 56` integer hides whether the link is `4x` or `1x`. The `ibstatus` line `(4X FDR)` shows the width. | Read `ibstatus` or `iblinkinfo` to see the width text, and compare it with the design width in the BOM. |
| 8. Counters read from the wrong device | An engineer reads `ethtool -S eth0` counters for an InfiniBand job, and sees nothing wrong. | `ibdev2netdev` shows that the InfiniBand device is `mlx5_1` on `ib0`. The Ethernet counters on `eth0` belong to a different card. | Run `ibdev2netdev` first, then read the counters for the device that carries the job traffic (`perfquery` on `mlx5_1`). |
| 9. Clearing counters during triage | After an incident, the baseline is gone, and no one can compute a change. | `perfquery -R` or `ibqueryerrors -k` cleared the cumulative history before anyone saved it. | Save read-only snapshots first. Use the evidence bundle in section 5.3 before any reset. |
| 10. Multi-rail confusion | A LID number is copied from one rail to a command on another rail, and the wrong server is checked. | LIDs are scoped to one subnet, so the same number can mean different servers on different rails. | Always pass `-C` and `-P` on multi-rail hosts, and record which rail each number came from. |

Start with the row whose symptom matches what your jobs show, then walk the gate it names.

When two rows seem to match, do not guess which one is right. Walk the gates named by both rows, starting from the lowest, and let the first failing gate decide. The method is designed to make that choice mechanical.

---

### Common mistakes (part 6.28)

These mistakes are the ones that cost the most time on a real fabric. Each one feels reasonable at the moment someone makes it, which is why they keep coming back.

1. Clearing counters before you capture a change. Resetting hardware counters with `perfquery -R` or `ibqueryerrors -k` during an incident erases the cumulative error and wait history. That history proves which port degraded. The reset also blinds peer engineers and UFM Telemetry collectors. Take two read-only snapshots separated by a fixed window, and compute the difference. A window is a set number of seconds, chosen before you start, so the two snapshots can be compared fairly. Most of the time, a window of a few minutes is enough to show an active fault. Shorter windows can miss a burst. Longer windows can blend two events into one number. Write the window length next to the result, so that someone else can reproduce the rate later.
2. Replacing optical cables based on a single non-zero cumulative total. A counter of several thousand on a switch port that has been up for weeks may have a current change of zero. A port with a modest total can still be failing actively if its daily error rate has accelerated forty-five-fold. Alert on the rate of change and the acceleration, not on the raw total.
3. Tuning collective timeouts while a physical port runs at single-lane width. Raising the collective retry and timeout variables only made the job hang longer before it aborted. The physical link at Gate 2 was already degraded. No amount of higher-layer tuning could restore the lost bandwidth. A timeout only changes how long you wait, not how fast the wire is.
4. Relying on `ibstat` alone for link width, or on typical latency alone in `ib_write_lat`. On many adapters, `ibstat` prints an active state and a rate number. It does not flag a four-lane port that fell back to one lane. When you check the lane width, use `iblinkinfo`, `ibstatus` or `mlxlink`. A normal typical latency can also hide a nearly threefold regression in the tail percentile.
5. Running `ibping` without starting the target server, or using `ifconfig` on `ib0`. Unlike ICMP ping, both `ibping` and `ibsysstat` need a user-space management datagram server, started with `-S`, on the destination node first. IP over InfiniBand hardware addresses are twenty bytes long, and legacy `ifconfig` truncates them. Inspect InfiniBand network interfaces with `ip addr`.

---


### Checkpoint questions (part 6.28)

<details>
<summary>**1. Why is a green "port Active" dashboard insufficient for operating an AI InfiniBand fabric?**</summary>

An active port only shows that lane training and the first Subnet Manager admission worked. The port can stay active after it has been negotiated down to single-lane width, or while its symbol errors accelerate. It can also carry a 20-to-1 static routing imbalance, or stall on downstream credit backpressure. A green dashboard can miss all of these.
</details>

<details>
<summary>**2. What is the difference between state, cumulative counters, and rates or deltas in InfiniBand telemetry?**</summary>

State is the port's instantaneous setup: link state, speed, width and assigned LID. Cumulative counters only go up, counting events since the last reset or reboot. Rates and deltas measure change across a time window. They show whether errors or stalls are happening, and whether they are speeding up, right now.
</details>

<details>
<summary>**5. How do `ibstat` and `ibstatus` differ when reporting Base lid, SM lid, and link speed on the dual-port MT4113 FDR HCA?**</summary>

`ibstat` prints Base lid and SM lid in decimal. On Port 1 these are `913` and `43`. On Port 2 they are `1361` and `698`. It prints the rate as a bare number. `ibstatus` prints the same LIDs in hexadecimal. On Port 1 these are `0x391` and `0x2b`. On Port 2 they are `0x551` and `0x2ba`. It also shows the default GID, and it prints the explicit width and mode text for four-lane FDR.
</details>

<details>
<summary>**6. What is the difference between `ibhosts`, `ibswitches`, `ibnodes`, `ibnetdiscover`, and `iblinkinfo`?**</summary>

`ibhosts` lists every Channel Adapter host node in the subnet. `ibswitches` lists every switch ASIC. `ibnodes` combines both lists. `ibnetdiscover` crawls the whole subnet over Virtual Lane 15 and outputs the full port-to-port topology graph. `iblinkinfo` prints one line per switch port, showing the negotiated state, speed, lane width and the connected peer.
</details>

<details>
<summary>**7. How do `ibping` and `ibsysstat` work, and why does `ibping` fail if you treat it like ICMP ping?**</summary>

Both `ibping` and `ibsysstat` exchange user-space General Services Interface management datagrams, not kernel ICMP packets. You must start a server daemon on the target node first, with `ibping -S` or `ibsysstat -S`, before you run the client command from another host.
</details>

<details>
<summary>**9. How do you distinguish the six primary error, discard, and wait counters in `perfquery`?**</summary>

`SymbolErrorCounter` counts physical lane coding violations. `LinkErrorRecoveryCounter` counts link retraining events. `LinkDownedCounter` counts failed recoveries that dropped the link and triggered an OpenSM Trap 128. `PortRcvErrors` counts corrupted incoming frames. `PortXmitDiscards` counts outbound packets dropped because of invalid routing, partition violations or Switch Head-of-Queue lifetime timeouts. `PortXmitWait` counts clock ticks spent waiting for downstream 64-byte flow-control credits. When the physical error changes are zero, a rising `PortXmitWait` means pure lossless congestion.
</details>

<details>
<summary>**13. How do `ibportstate` and `mlxconfig` differ from the other read-only diagnostic utilities, and how do you safely isolate a flapping switch port?**</summary>

Unlike the read-only inspection tools, `ibportstate` and `mlxconfig` change live port states or non-volatile adapter firmware settings. After you capture a read-only evidence bundle, you isolate a flapping switch port with `ibportstate` and the `disable` action. That stops the port from generating Trap 128 heavy sweeps until the cable is replaced.
</details>

<details>
<summary>**18. State the seven gates of the bottom-up InfiniBand troubleshooting workflow in exact order.**</summary>

In bottom-up order, the seven gates are Gate 1 Inventory and Recent Change, Gate 2 Physical and Link State, Gate 3 Subnet Management Control Plane, Gate 4 Routing and Partitioning, Gate 5 Host-Memory RDMA, Gate 6 GPUDirect RDMA and PCIe or NUMA Locality, and Gate 7 Collective and Application Layer.
</details>

---

## Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means, and a fix. Work through the checks before you change anything. Start with the symptom. Look at the wide picture first, collect evidence, fix the smallest thing you can, and then check that the symptom is gone.

Commands marked `(not verified here)` are standard tools or flags that the source material did not run on a live fabric. Check their flags against your version before you run them.

#### Case 1: ibstat shows a port in Down or Polling, and never reaches Initializing

Situation: a new GPU node was cabled into the InfiniBand rail today. Its job cannot start. On the node, `ibstat` shows `State: Down` and `Physical state: Polling` on `mlx5_2`. The green light on the switch port is off.

What you check first:

1. `ibstat mlx5_2` and `ibstatus mlx5_2` on the node, to read both the physical and the logical state in one pass.
2. `ibdev2netdev` (not verified here) to confirm that `mlx5_2` is the port you think it is.
3. `iblinkinfo` (not verified here) on the switch, to read the far-end port state, speed and width.
4. `mlxlink -d mlx5_2 -c -m` on the node, to check whether the transceiver and the cable answer at all.
5. Physical inspection of the cable seating and the transceiver, with the cable end looked over for dirt.

What the output tells you: `Polling` in the physical state means the port has not found a link partner yet. The node is still searching. `State: Down` is the logical state that goes with it, so no packet can move. If the far-end switch port also shows no link, the fault is in the cable, the optic or the switch port. If the far-end port is up and this node's port still polls, the fault is on the node side, such as a loose or wrong transceiver. Logical `Initializing` only appears after the physical state reaches `LinkUp`, so you do not work on the logical state yet.

The fix: reseat the cable and the transceiver at both ends, and clean the optical end faces. If `mlxlink` still cannot read the module, replace the cable or the transceiver. Run `ibstat` again. Wait for `Physical state: LinkUp`, and then watch the logical state move through `Initializing` to `Active`. Do not reset the switch port until the cable check is done. A reset without evidence makes the next step harder.

#### Case 2: Every new port stays in Initializing, with Base lid 0 and SM lid 0

Situation: after maintenance on the management host, several ports show `Physical state: LinkUp`, but `State: Initializing`, `Base lid: 0` and `SM lid: 0`. Existing jobs still run. New jobs hang at startup.

What you check first:

1. `sminfo` from a management host, to see whether one authoritative master exists, and whether its activity count is still climbing.
2. `ibstat` on one affected node, to confirm the Base LID and SM LID are both zero.
3. On the SM host, check the Subnet Manager service and its log (`systemctl status opensm` and the OpenSM log path are not verified here). If you run UFM, check the UFM HA state in its interface.
4. `smpquery nodedesc <lid>` and `saquery <lid>` for an affected LID that you know is cabled, to test whether the database and the hardware still agree.
5. `ibdiagnet -o /var/tmp/ibdiagnet2`, to run the Subnet Manager stage and see the summary.

What the output tells you: `sminfo` with no master, or with a frozen activity count, means the Subnet Manager is down or stuck. The ports are physically fine. They are waiting for an address from a control plane that is not working. A `saquery` timeout, with a good `smpquery` answer, is the same pattern. It points to a wedged SA daemon. If `sminfo` shows a master but the ports still sit at LID zero, look at the sweep log for a blocked heavy sweep.

The fix: restore one active master Subnet Manager. Before you start it, check that `opensm.conf` and `partitions.conf` match the approved copies, using the checksum comparison from the HA section. If UFM runs as an HA pair, fail over to the healthy appliance. Then watch `ibstat` on the affected ports until `Base lid` is non-zero and `State: Active`. Do not restart the host HCA drivers to fix a Subnet Manager problem.

#### Case 3: Intermittent collective timeouts, with a switch port that shows link-down and symbol-error changes

Situation: a training job reports collective timeouts that come and go. One switch port, on leaf `12`, appears in the `iblinkinfo` output with a state that keeps changing. The team asks whether to replace the cable.

What you check first:

1. `iblinkinfo` (not verified here) on the leaf switch, and filter to the suspect port, to read its current state, speed and width.
2. `perfquery -x <switch-lid> 12` to read the 64-bit counters for that port, and write down every value.
3. Wait five minutes under the same load, and run `perfquery -x <switch-lid> 12` again. Subtract the two readings for each counter.
4. `ibqueryerrors --counters` (not verified here) for a subnet-wide view of ports with non-zero counters, to see whether the problem is isolated.
5. `mlxlink -d <hca-or-switch-device> -c -m` on both ends of the link, to read per-lane BER and the optical power levels.

What the output tells you: if `SymbolErrorCounter` and `LinkDownedCounter` both rise between the two readings, the problem is physical. Compare the rate with the earlier window. A rate that is speeding up points to a failing optic or cable. If the error counters stay flat and `PortXmitWait` rises, the link is clean, and the port is waiting for downstream credits. That is congestion, not a bad cable. Do not replace a cable on congestion evidence alone.

The fix: for a physical fault, save the evidence first, then isolate the port with `ibportstate <switch-lid> 12 disable`. Clean or replace the optic or cable, using the serial number from `mlxlink -m`. Re-enable the port with `ibportstate <switch-lid> 12 enable`, and confirm that the error counter changes are zero under load. For a congestion finding, follow the `PortXmitWait` gradient to the root of the congestion tree instead.

#### Case 4: A fabric-wide ibdiagnet sweep finds a bad cable or optic after maintenance

Situation: a technician moved several cables during a maintenance window. Afterwards, multi-node jobs are slower, and no single port has been flagged by the team. The request is to find the faulty link, not to guess.

What you check first:

1. Run `ibdiagnet -o /var/tmp/ibdiagnet2 --ber_test --pm_pause_time 30` from a management host, and wait for it to finish.
2. Read the stage summary in order, starting from discovery. Note the first stage that reports an error.
3. Open `ibdiagnet2.lst` and `ibdiagnet2.log` in `/var/tmp/ibdiagnet2/`, and find the lines for the failing stage.
4. For the port named in the failing line, run `mlxlink -d <device> -c -m` on the local end, and on the far end if you can reach it.
5. Compare the topology with the rail map from before maintenance, using `ibnetdiscover` (not verified here) on the subnet.

What the output tells you: a Links Check error with a width below `4x` points to a damaged cable or a dirty connector. A BER Test error with normal width points to a marginal optic or DAC. The `mlxlink` output then tells you which lane is bad. One lane with out-of-range Rx power, against normal values on the other lanes, is a dirty or failing optic on that lane. A topology mismatch in the Discovery or Links Check stage points to a swapped cable, not a bad part.

The fix: replace the cable or module that the report names. Record its serial number from `mlxlink -m` in the change log. Then rerun the same `ibdiagnet` command, and confirm that every stage passes. Fix the first failing stage first, and only then check the later ones.

#### Case 5: One node shows about a quarter of the bandwidth that its peers show

Situation: `ib_write_bw` between two nodes shows about `100 Gbps`. Its peers, on the same rail, show about `400 Gbps`. Collectives that touch this node run slowly, and the node is the slowest in every step.

What you check first:

1. `ibstatus` on the slow node, and on a healthy peer, to compare the `rate` line for the same device.
2. `iblinkinfo` (not verified here) for the switch port that connects to the slow node, to read the negotiated width and speed from the far end.
3. `mlxlink -d <device> -c` on the slow node, to read the speed mask, the cable speed and the lane status.
4. `ibv_devinfo -v -d mlx5_0`, to check `active_mtu`, `phys_state` and `state` on the slow node.
5. `ibdev2netdev` (not verified here), to confirm that the device you tested is the one that carries the job traffic.

What the output tells you: `100 Gb/sec` with a width of `1X` means that only one lane trained, so the link is degraded. A `100 Gb/sec` result with a width of `4X` means the link trained at a lower speed generation than the design, so the cable or the firmware speed setting needs a look. If `phys_state` is not `LINK_UP`, the cause is the physical link, not the bandwidth tuning. An `active_mtu` of `2048` does not explain a bandwidth drop by itself. It causes a QP to RTR failure, if the requested path MTU is higher.

The fix: for a width fault, clean and reseat the cable and the optics, or replace the cable, and confirm that `ibstatus` shows `4X` at full rate. For a speed-generation mismatch, check the cable's supported speed mask in `mlxlink`, and replace a cable that cannot carry the design speed. Do not change adapter firmware with `mlxconfig` during the incident unless the change is approved. Rerun `ib_write_bw` with NUMA pinning, and compare the result with the peers.

#### Case 6: UFM raises a burst of alarms and the on-call engineer must triage them

Situation: UFM shows dozens of alarms within ten minutes. They include port health alarms, a Trap 128 storm and one event that says the Subnet Manager role moved. The on-call engineer must decide what to act on first, and what to leave alone.

What you check first:

1. Open the UFM events list through the REST API, for example `curl -sk -u admin:<password> https://ufm-vip.cluster.local/ufmRest/app/events`, and sort the alarms by time. The address and the password must come from your own environment.
2. `sminfo`, to check that exactly one master exists, and that the role change finished. A master that is stable is more important than any single port alarm.
3. The ports resource through the REST API, for example `/ufmRest/resources/ports`, to map each alarm to a LID or PortGUID. Use PortGUID, because LIDs can change after a sweep.
4. `ibnetdiscover` (not verified here), to confirm that the topology names match the alarm names.
5. The counter history from UFM Telemetry, for the alarming ports. Look at the change, not the total.

What the output tells you: a Trap 128 storm that follows a `LinkDownedCounter` rise is a physical problem on the ports that dropped. The storm is the result, not the cause. A Subnet Manager role change with a stable master and a short gap in the events is a control-plane event that has ended. A P_Key or partition alarm points at the partition configuration, not at the cables. Alarms that all share one rail, leaf or switch point at that shared part.

The fix: work the gates from the bottom. Start with the physical alarms on the earliest port in time, and isolate that port only after the evidence is saved. Check the Subnet Manager state, and confirm that the HA checksums match. Acknowledge or close each alarm only after its gate has a recorded result. Afterwards, update the alert thresholds so they use the rate of change, and archive the incident evidence bundle with the alarm export.

---

