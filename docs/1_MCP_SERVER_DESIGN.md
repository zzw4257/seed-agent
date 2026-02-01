# MCP Server Design & Implementation

## 1. Overview
The SEED Emulator MCP Server acts as the bridge between the AI Agent and the underlying SEED Emulator (Python-based network simulation framework). It exposes a standardized set of tools via the **Model Context Protocol (MCP)**, allowing the agent to manipulate network topologies as if calling functions.

## 2. Architecture
```mermaid
graph TD
    Agent[AI Agent] <-->|MCP Protocol| MCPServer[MCP Server (FastMCP)]
    MCPServer <-->|Direct Call| ToolFunctions[Tool Implementations]
    ToolFunctions <-->|Manipulates| RuntimeState[Runtime Singleton]
    RuntimeState <-->|Calls| SeedEmulator[SEED Emulator Lib]
    RuntimeState -->|Generates| OutputFiles[Docker Output Dir]
```

### 2.1 Technology Stack
- **Framework**: `FastMCP` (python-sdk)
- **Transport**: Stdio (Standard Input/Output)
- **Core Library**: `seedemu` (SEED Emulator)
- **State Management**: In-memory Singleton (`Runtime`)

## 3. Runtime State Management
The `Runtime` class (`runtime.py`) maintains the consistency of the simulation session.

### 3.1 Responsibilities
- **Singleton Access**: Ensures all tools modify the same emulation object.
- **Object Registry**: Maps names (e.g., "as100", "router1") to python objects.
- **Execution Log**: Records operation history for debugging.
- **Lifecycle Management**: Handles `Emulator` initialization and rendering.

### 3.2 Key Methods
- `get_emulator()` / `get_base()`: Lazy initialization of SEED components.
- `register_object(name, obj)`: Stores created nodes for later retrieval.
- `find_node_by_name(name)`: Global lookup across all ASes.
- `reset()`: Clears all state for a fresh start.

## 4. Tool Registry
Tools are categorized by function. All run synchronously.

### 4.1 Infrastructure Tools
| Tool | Args | Description | Side Effects |
|------|------|-------------|--------------|
| `create_as` | `asn: int` | Creates an Autonomous System | Registers `as{asn}` object |
| `create_ix` | `asn: int`, `name: str` | Creates an Internet Exchange | Registers IX object |
| `create_node` | `name: str`, `asn: int`, `role: str` | Creates Router or Host | Validates AS exists; Registers node object |

### 4.2 Connectivity Tools
| Tool | Args | Description | Logic |
|------|------|-------------|-------|
| `connect_nodes` | `node1_name`, `node2_name` | Connects 2 nodes | **Same AS**: Direct Link<br>**Diff AS**: Cross-Connect (Peering) |
| `connect_to_ix` | `node_name`, `ix_asn` | Connects Router to IX | Requires node to be Router type |

### 4.3 Routing & Configuration
| Tool | Args | Description |
|------|------|-------------|
| `enable_routing_layers` | `layers: List[str]` | Enables protocols (Ospf, Bgp, Ebgp, Ibgp) |
| `configure_ix_peering` | `ix_asn`, `asn1`, `asn2`, `relationship` | Configures BGP relationships (Peer, Provider, Customer) |
| `configure_direct_peering` | `asn1`, `asn2`, `relationship` | Direct private peering (Cross-Connect) |

### 4.4 Service Deployment
| Tool | Args | Description |
|------|------|-------------|
| `install_service` | `node_name`, `service_type`, `params` | Installs WebService, DNS, etc. |
| `render_simulation` | - | Finalizes topology, generates configs, renders to files |

### 4.5 Docker Orchestration
| Tool | Args | Description |
|------|------|-------------|
| `compile_simulation` | `output_dir` | Generates `docker-compose.yml` and assets |
| `build_images` | - | Runs `docker-compose build` |
| `start_simulation` | - | Runs `docker-compose up -d` |
| `stop_simulation` | - | Runs `docker-compose down` |
| `list_containers` | - | Returns active container status |

### 4.6 Dynamic Analysis
| Tool | Args | Description | mechanism |
|------|------|-------------|-----------|
| `exec_command` | `container`, `command` | Runs shell cmd | `docker exec` |
| `get_logs` | `container` | Fetches logs | `docker logs` |
| `ping_test` | `source`, `target`, `count` | Connectivity check | `ping -c {count}` |

## 5. Security & Limitations
- **Local Execution**: The server runs with the user's permissions.
- **Docker Privilege**: Requires access to Docker daemon (often necessitates `sudo` or `docker` group).
- **Network Isolation**: Tools clean up previous networks, but port conflicts (e.g., BGP 179) can occur on host network mode.
