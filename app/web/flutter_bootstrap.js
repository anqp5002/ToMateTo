{{flutter_js}}
{{flutter_build_config}}

const buildVersion = {{flutter_service_worker_version}};
if (buildVersion) {
  for (const build of _flutter.buildConfig.builds) {
    if (build.mainJsPath) {
      // Use a separate cache entry for each generated Flutter build.
      build.mainJsPath += "?build=" + encodeURIComponent(buildVersion);
    }
  }
}

_flutter.loader.load({
  serviceWorkerSettings: { serviceWorkerVersion: buildVersion },
});
