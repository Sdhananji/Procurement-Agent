from app.graph.nodes import parser

result = parser.invoke(
    "Extract details. Catalog: SH-001 Men's Black School Shoes. "
    "Branches: Colombo, Kandy, Galle. "
    "Request: 500 pairs of Men's Black School Shoes for Colombo"
)
print(result)