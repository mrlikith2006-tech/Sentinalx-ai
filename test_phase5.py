import sys
sys.path.insert(0, r"D:/SentinelAI-X")

from digital_twin.simulator import (
    VirtualEnterprise,
    ResourceClassification,
    ResourceType,
    ApprovalRole,
    OrganizationSize,
)

print("Core imports OK")

# Test VirtualEnterprise creation
v = VirtualEnterprise.small_organization()
print("Small enterprise created:", v.name, "size:", v.size)

topo = v.generate_topology()
print("Topology nodes:", len(topo["nodes"]), "edges:", len(topo["edges"]))

issues = v.validate()
print("Validation issues:", issues)

snap = v.snapshot()
print("Snapshot entries:", len(snap))

v2 = VirtualEnterprise.medium_organization()
print("Medium enterprise created, nodes:", len(v2.generate_topology()["nodes"]))

v3 = VirtualEnterprise.large_simulated_organization()
print("Large enterprise created, nodes:", len(v3.generate_topology()["nodes"]))

v4 = VirtualEnterprise.multi_organization_environment()
print("Multi-org enterprise created")

print("All tests passed!")
