SHELL := /bin/bash

.PHONY: setup-git

setup-git:
	@read -p "Enter your GitHub username: " GITHUB_USER; \
	read -s -p "Enter your GitHub Personal Access Token (PAT): " GITHUB_TOKEN; \
	echo ""; \
	git config --global credential.helper store; \
	echo "https://$$GITHUB_USER:$$GITHUB_TOKEN@github.com" > ~/.git-credentials; \
	chmod 600 ~/.git-credentials; \
