package httpapi

import (
	"embed"
	"html/template"
	"log/slog"
	"net/http"
)

// Public web pages the Play Store asks for: a privacy policy and a way to delete the account
// without the app. Both are served by the backend so they always match what it stores.

//go:embed pages/*.html
var pageFiles embed.FS

var pageTmpl = template.Must(template.ParseFS(pageFiles, "pages/*.html"))

type pageData struct {
	Contact string
	Updated string
}

func (api *API) page(name string) http.HandlerFunc {
	return func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Header().Set("Content-Security-Policy",
			"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; form-action 'none'; frame-ancestors 'none'")
		if err := pageTmpl.ExecuteTemplate(w, name, pageData{Contact: api.cfg.ContactEmail, Updated: "23 December 2026"}); err != nil {
			slog.Error("page", "name", name, "err", err)
		}
	}
}
