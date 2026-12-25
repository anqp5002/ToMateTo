// Preserve only the public error contract needed by Flutter.
fn filter_errors(response) {
    let errors = response.body.errors;
    if errors == () || errors.len == 0 { return; }
    let safe = [];
    for error in errors {
        let ext = error.extensions;
        if type_of(ext) != "map" { ext = #{}; }
        let code = ext.code;
        let allowed = ["UNAUTHENTICATED", "FORBIDDEN", "VALIDATION_FAILED",
                       "NOT_FOUND", "NOT_AVAILABLE", "ALREADY_EXISTS", "CONFLICT",
                       "RATE_LIMITED", "INTEGRATION_UNAVAILABLE", "INTERNAL_ERROR"];
        if code == "SUBREQUEST_HTTP_ERROR" { code = "INTEGRATION_UNAVAILABLE"; }
        if !(code in allowed) { code = "INTERNAL_ERROR"; }
        let output = #{code: code};
        if type_of(ext.retryAfterSeconds) == "i64" && ext.retryAfterSeconds >= 0 {
            output.retryAfterSeconds = ext.retryAfterSeconds;
        }
        if type_of(ext.fieldErrors) == "array" {
            let fields = [];
            for field in ext.fieldErrors {
                if type_of(field) == "map" && type_of(field.field) == "string" && type_of(field.code) == "string" {
                    fields.push(#{field: field.field, code: field.code});
                }
            }
            output.fieldErrors = fields;
        }
        safe.push(#{message: code, extensions: output});
    }
    response.body.errors = safe;
}

fn supergraph_service(service) {
    service.map_response(Fn("filter_errors"));
}
