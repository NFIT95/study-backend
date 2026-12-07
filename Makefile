SHELL := /bin/bash

.PHONY: setup-git

setup-git:
	@read -p "Enter your GitHub username: " GITHUB_USER; \
	read -s -p "Enter your GitHub Personal Access Token (PAT): " GITHUB_TOKEN; \
	echo ""; \
	if [ -z "$$GITHUB_USER" ] || [ -z "$$GITHUB_TOKEN" ]; then \
		echo "Error: username and PAT cannot be empty." >&2; \
		exit 1; \
	fi; \
	git config --global credential.helper store; \
	git config --global user.email "nicola.filosi@hotmail.it"; \
	git config --global user.name "NFIT95"; \
	printf "protocol=https\nhost=github.com\nusername=%s\npassword=%s\n" "$$GITHUB_USER" "$$GITHUB_TOKEN" | git credential approve; \
	chmod 600 ~/.git-credentials; \
	echo "Git credentials saved."
