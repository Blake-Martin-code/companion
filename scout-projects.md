# Project vs Drive Architecture

## Project

- Filesystem many chats can access for enhanced workflows

**Bucket structure:** `minio bucket / user.id / project.id /`

Contains:

- `/sources`: Raw vector data (.jsonl)
- `/artifacts`: AI generated files 
- `/notes`: AI generated notes (project overview, data dictionary, preferences, etc)
- `/instructions`: User defined instructions (specific instructions for types of roles)
- `/uploads`: Processed user uploads

## Drive

- Personal store for user files
- Can port files over to a project or chat
- Files are not linked to project files
    * If a file is ported from drive to a project it is now a copy. They are not linked.

-----

## 2 Multi-Agent Architectures

### Assistant

- Similar to current Scout agent
- Uploaded files and Agent files stored in agent state
- NO access to filesystem
- Can be added to project
- When added to project, agent state files get taken from agent state and put into filesystem
- Source display will have to parse agent response and query vector database manager with Chunk IDs. This is because a sub agent will do research and return a cited response to the main agent so the sources will have to be parsed. This allows indepth research
- UI display, same as current.

### Companion

- Similar to Assistant but has access to filesystem
- Has todo tools for extended abilities/workflows
- When added to project, agent source display will have to parse agent response and query vector database manager with Chunk IDs or get them from `.jsonl` files
- project file system display in side bar in addition to showing the files as artifacts when clicked on.
- if a file is uploaded or ported over from 'drive' it gets processed to a .md file with the same name. It is a copy of the file and not linked.

### Purpose

The purpose of the two agent architectures is to deal with the issue that if we only have the companion mode then every chat will have its own filesystem. This means ALOT of file systems in the database.

only a companion mode means that combining a two file systems becomes to complicated. how would you merge multiple data dictionaries, project overviews, etc if the file structure is stochastic??

### Extra

- An assistant chat that has been added to a project can not be removed or added to another project. It can be completely deleted. e.g., a chat can only belong to 1 project and cannot be added to a different one.

## Integration Process

1. Start with Assistant (multi agent architecture no filesystem, just with agent state files)
    * No projects at all 
    * This will allow us to get the base architecture down and new source parsing in place.
    * this will allow us to also get sub agent work display/loading working and inplace 
    * this will also allow us to decide 
2. add companion architecture with file system (projects)
    * once the assistant is in place then it will be MUCH easier to integrate another architecture with a file system and add projects to it.

## Questions/Answers

1.

## Potential alternatives

Assistant: (light weight research/Q&A) \
├── Standalone Chat (ephemeral, agent state only) \
├── Normal agent tools (no dedicated filesystem) \
└── Potentially add filesystem but with dedicated prompts so only /upload and /artifacts exist. When merged with projects those get added. \
└── Drive Integration (reference user files, don't copy, read only) \
└── Sub-agents handle large files via chunked reads

Assistant Dir:
/artifacts (chat owned)
/upload (chat owned)
/instructions (user owned)
/drive (user owned)

Projects: \
├── Multiple chats can access same project \
├── Add chats to projects (permanent binding) \
├── Shared project filesystem \
└── Drive Integration (reference user files, don't copy, read only) \
└── Sub-agents handle large files via chunked reads
└── Extended capabilities (todo tools, workflows)

Projects Dir:
/artifacts (project owned)
/upload (project owned)
/sources (project owned)
/notes (project owned)
/instructions (user owned)
/drive (user owned)

Drive Service (External to agent)
├── User manages files (upload, organize, delete)
├── Version control handled by Drive service
├── Agent only has read access (always sees current version)
└── Each user only sees their own Drive

Drive Integration - will need a mongo database where the files are preprocessed through the document processor. will need a path key that has the same path as how it is stored in drive

There will be two file systems. 
1. Project file system
2. drive file system (read only)

To the agent they will appear as one, just with different paths/roots. but in the back end they will be 2 separate file systems.

2 file systems will mean that the drive can implement versioniong if it so pleases. The agent will only see the newest version.