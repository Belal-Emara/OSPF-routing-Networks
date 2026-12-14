# Multi-Area OSPFv2 Lab in GNS3

A nine-router OSPFv2 network split into three areas, built and tested in GNS3. Every router has its own LAN, each area is a triangle so there is always an alternative path, and Area 2 has a switch segment where a DR/BDR election takes place.

## Demo video

[Watch the project description video](https://drive.google.com/drive/folders/1oYL7Bk7ehZ2Xvcn4ez18yU7Awy6QPdg3?usp=drive_link)

## Contents

- [Topology](#topology)
- [Addressing plan](#addressing-plan)
- [OSPF design](#ospf-design)
- [Configuration examples](#configuration-examples)
- [Repository layout](#repository-layout)
- [Reproducing the lab](#reproducing-the-lab)
- [Results](#results)
- [Verification commands](#verification-commands)
- [Failure tests](#failure-tests)
- [How OSPF picks the alternative path](#how-ospf-picks-the-alternative-path)

## Topology

![GNS3 topology](docs/topology.png)

| Area | Routers | Notes |
|---|---|---|
| Area 0 (backbone) | R7, R8, R9 | Triangle R7-R8-R9 |
| Area 1 | R1, R2, R3 | Triangle R1-R2-R3, attached to the backbone through R7-R1 |
| Area 2 | R4, R5, R6 | Triangle R4-R5-R6 plus `Switch1`, attached to the backbone through R8-R4 |

- **R7** is the ABR between Area 0 and Area 1.
- **R8** is the ABR between Area 0 and Area 2.
- The DR/BDR/DROther election happens only on the `Switch1` segment in Area 2, away from the backbone. Every other router-to-router link is point-to-point.

## Addressing plan

**LANs and loopbacks.** Router `Rn` has the LAN `192.168.n.0/24` (the router uses `.1`) and the loopback `n.n.n.n/32`, which is also its OSPF router ID.

**WAN links.**

| Link | Network | Area | Addresses | OSPF network type |
|---|---|---|---|---|
| R7 - R9 | 10.0.79.0/30 | 0 | R7 .1 / R9 .2 | point-to-point |
| R7 - R8 | 10.0.78.0/30 | 0 | R7 .1 / R8 .2 | point-to-point |
| R8 - R9 | 10.0.89.0/30 | 0 | R8 .1 / R9 .2 | point-to-point |
| R7 - R1 | 10.0.17.0/30 | 1 | R7 .1 / R1 .2 | point-to-point |
| R1 - R2 | 10.1.12.0/30 | 1 | R1 .1 / R2 .2 | point-to-point |
| R1 - R3 | 10.1.13.0/30 | 1 | R1 .1 / R3 .2 | point-to-point |
| R2 - R3 | 10.1.23.0/30 | 1 | R2 .1 / R3 .2 | point-to-point |
| R8 - R4 | 10.0.48.0/30 | 2 | R8 .1 / R4 .2 | point-to-point |
| R4 - R5 | 10.2.45.0/30 | 2 | R4 .1 / R5 .2 | point-to-point |
| R4 - R6 | 10.2.46.0/30 | 2 | R4 .1 / R6 .2 | point-to-point |
| R5 - R6 | 10.2.56.0/30 | 2 | R5 .1 / R6 .2 | point-to-point |
| Switch1 | 10.2.100.0/29 | 2 | R4 .1 / R5 .2 / R6 .3 | broadcast (DR/BDR election) |

## OSPF design

- **Router IDs** come from the loopbacks (`router-id n.n.n.n`).
- **`auto-cost reference-bandwidth 1000`** on every router, so a FastEthernet link costs 10.
- **`network` statements** advertise the loopback, the LAN and every WAN link, each in the area of that link.
- **Passive interface** on every LAN, so no hellos are sent toward end devices while the LAN is still advertised. Never make a router-to-router interface passive.
- **`ip ospf network point-to-point`** on every direct router-to-router link, so no election happens there.
- **DR/BDR priorities** on the `Switch1` segment: R4 = 200 (DR), R5 = 100 (BDR), R6 = 1 (DROther).

## Configuration examples

Interface names depend on how the links are cabled in GNS3. The ones below are the ones used in this lab.

**R3 (Area 1), from the saved startup-config:**

```
interface Loopback0
 ip address 3.3.3.3 255.255.255.255
!
interface FastEthernet0/0
 description LAN
 ip address 192.168.3.1 255.255.255.0
!
interface FastEthernet1/0
 description to R1
 ip address 10.1.13.2 255.255.255.252
 ip ospf network point-to-point
!
interface FastEthernet1/1
 description to R2
 ip address 10.1.23.2 255.255.255.252
 ip ospf network point-to-point
!
router ospf 1
 router-id 3.3.3.3
 auto-cost reference-bandwidth 1000
 passive-interface FastEthernet0/0
 network 3.3.3.3 0.0.0.0 area 1
 network 10.1.13.0 0.0.0.3 area 1
 network 10.1.23.0 0.0.0.3 area 1
 network 192.168.3.0 0.0.0.255 area 1
```

**R4 (Area 2, the DR on `Switch1`):**

```
interface FastEthernet1/0
 description to Switch1
 ip address 10.2.100.1 255.255.255.248
 ip ospf priority 200
interface FastEthernet1/1
 description to R6
 ip address 10.2.46.1 255.255.255.252
 ip ospf network point-to-point
interface FastEthernet2/0
 description to R8
 ip address 10.0.48.2 255.255.255.252
 ip ospf network point-to-point
interface FastEthernet2/1
 description to R5
 ip address 10.2.45.1 255.255.255.252
 ip ospf network point-to-point
!
router ospf 1
 router-id 4.4.4.4
 auto-cost reference-bandwidth 1000
 passive-interface FastEthernet0/0
 network 4.4.4.4 0.0.0.0 area 2
 network 192.168.4.0 0.0.0.255 area 2
 network 10.0.48.0 0.0.0.3 area 2
 network 10.2.45.0 0.0.0.3 area 2
 network 10.2.46.0 0.0.0.3 area 2
 network 10.2.100.0 0.0.0.7 area 2
```

R5 and R6 use `ip ospf priority 100` and `ip ospf priority 1` on their `Switch1` interfaces. The other routers follow the same pattern with their own addresses and areas.

## Repository layout

```
.
├── docs/
│   ├── topology.png
│   └── OSPF-Project-Report.docx
├── results/
│   └── ospf_test_results.txt
└── README.md
```

## Reproducing the lab

1. In GNS3, add nine Cisco IOS routers named `R1` to `R9` and an Ethernet switch named `Switch1`, and cable them as in the topology. The lab was built with IOS 15.2, with enough FastEthernet interfaces per router (R4 needs five).
2. Give each router its loopback, LAN and WAN addresses from the [addressing plan](#addressing-plan), and run `no shutdown` on every used interface.
3. Configure OSPF on each router as in the [design](#ospf-design): router ID, `reference-bandwidth`, `network` statements with the right area, passive LAN, `point-to-point` on the direct links.
4. Set the priorities on the `Switch1` interfaces of R4, R5 and R6.
5. Wait about 40 seconds and check that all neighbors are `FULL`.
6. Save the configuration on each router with `write memory`, and save the GNS3 project.

A LAN interface stays `up/down` until something is cabled to it (a VPCS or a switch). An `up/down` LAN is not advertised by OSPF, so give every LAN a connected device.

## Results

| Check | Result |
|---|---|
| Adjacencies | All FULL. Point-to-point links show `FULL/ -`. |
| ABRs | R7 and R8 report `It is an area border router`. |
| LAN to LAN reachability | 72 of 72 ping pairs at 100% |
| Area 1 failure (R1-R3) | Path R1 > R3 (metric 20) becomes R1 > R2 > R3 (metric 30) |
| Area 0 failure (R7-R8) | Path to the LAN of R5 goes from metric 40 to 50, through R9 |
| DR/BDR on Switch1 | R4 = DR, R5 = BDR, R6 = DROTHER |
| DR failover | When the DR goes down, R5 becomes DR and R6 becomes BDR. When R4 returns it is DROTHER, even with priority 200, because the election is non-preemptive. |

The full outputs are in [`results/ospf_test_results.txt`](results/ospf_test_results.txt) and the write-up is in [`docs/OSPF-Project-Report.docx`](docs/OSPF-Project-Report.docx).

## Verification commands

```
show ip ospf neighbor
show ip route ospf
show ip ospf interface brief
show ip protocols
show ip ospf database
show ip ospf interface FastEthernet1/0      ! DR / BDR state (name depends on your cabling)
ping 192.168.6.1 source 192.168.2.1
traceroute 192.168.4.1 source 192.168.3.1
```

- `O` marks an intra-area route and `O IA` an inter-area route learned through an ABR.
- Type 1 (Router) and Type 3 (Summary) LSAs appear in every area. A Type 2 (Network) LSA appears only in Area 2, where the DR of the `Switch1` segment creates it.
- Use `source` with the LAN address in `ping` and `traceroute` to prove that the LANs reach each other, not only the router interfaces.

## Failure tests

**Link failure (example: Area 1, link R1-R3).** On R1, using the interface that goes to R3:

```
R1# traceroute 192.168.3.1 source 192.168.1.1
R1# show ip route 192.168.3.1
R1# configure terminal
R1(config)# interface FastEthernet1/0
R1(config-if)# shutdown
R1(config-if)# end
```

Wait about 10 seconds and repeat the `traceroute` and `show ip route`: the path now goes through R2 with a higher metric. Restore the link with `no shutdown`. The same test works in Area 0 (link R7-R8).

**DR failover (Area 2).** On R4, shut down the `Switch1` interface and wait about 45 seconds (the dead timer is 40 seconds):

```
R4(config)# interface FastEthernet1/0
R4(config-if)# shutdown
```

Then `show ip ospf interface` on the `Switch1` interface of R5 and R6: R5 is now DR and R6 is BDR. After `no shutdown` on R4, it returns as DROTHER, because the election is non-preemptive. To make R4 the DR again, bounce the `Switch1` interface on R4, R5 and R6 at the same time so the election restarts.

## How OSPF picks the alternative path

1. The router detects that the link is down: immediately if the interface goes down, otherwise when the dead timer (40 seconds by default) expires.
2. It originates a new Router LSA (Type 1) without that link and floods it through the area.
3. Every router in the area updates its link-state database and runs SPF (Dijkstra) again.
4. Each destination takes the path with the lowest total cost, where interface cost = reference bandwidth / interface bandwidth. Equal-cost paths are all installed.
5. If the failure is inside another area, the ABR updates its Type 3 Summary LSAs so the other areas learn the new metric.
