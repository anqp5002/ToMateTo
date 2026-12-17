// B-Duy2: validate the actual Router schema in addition to the fast Python tests.
const { execFileSync } = require("node:child_process");
const { readFileSync, writeFileSync } = require("node:fs");
const path = require("node:path");
const { composeServices } = require("@apollo/composition");
const { Supergraph } = require("@apollo/federation-internals");
const { parse, validate } = require("graphql");
const yaml = require("yaml");

const backend = path.resolve(__dirname, "..");
const router = path.resolve(backend, "../infra/router");
const config = yaml.parse(readFileSync(path.join(router, "supergraph.yaml"), "utf8"));
const services = Object.entries(config.subgraphs).map(([name, subgraph]) => ({
  name,
  url: subgraph.routing_url,
  typeDefs: parse(readFileSync(path.resolve(router, subgraph.schema.file), "utf8")),
}));
const result = composeServices(services);
if (result.errors) {
  for (const error of result.errors) console.error(error.message);
  process.exit(1);
}

const schema = Supergraph.build(result.supergraphSdl).apiSchema().toGraphQLJSSchema();
// Reuse the Dart template extractor, including both login and recovery variants.
const extractOperations = `
import json
from tests.contract.test_fe_operations import APP_LIB_DIR, checked_operations
print(json.dumps([dict(file=str(op.file), name=op.name, source=op.source)
                  for op in checked_operations(APP_LIB_DIR)]))
`;
const pythonPaths = [backend, path.join(backend, "src"), path.dirname(backend), process.env.PYTHONPATH];
const operations = JSON.parse(
  execFileSync("python", ["-c", extractOperations], {
    cwd: backend,
    encoding: "utf8",
    env: { ...process.env, PYTHONPATH: pythonPaths.filter(Boolean).join(path.delimiter) },
  }),
);
const errors = operations.flatMap((op) =>
  validate(schema, parse(op.source)).map((error) => `${op.file} (${op.name}): ${error.message}`),
);
if (errors.length) {
  console.error(errors.join("\n"));
  process.exit(1);
}
if (process.argv[2]) writeFileSync(process.argv[2], result.supergraphSdl);
console.log(`Apollo: ${services.length} subgraphs, ${operations.length}/${operations.length} Flutter operations valid`);
