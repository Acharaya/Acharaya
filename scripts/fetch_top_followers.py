
import requests
import json
import os
import sys
import re
import html as html_lib
from time import sleep
from functools import partial
from dataclasses import dataclass
from typing import Optional

MAX_RETRIES = int(os.environ.get("MAX_RETRIES", 3))
PAGE_SIZE = int(os.environ.get("PAGE_SIZE", 100))  # GitHub GraphQL max is 100
TABLE_COLUMNS = int(os.environ.get("TABLE_COLUMNS", 7))

QUERY_TEMPLATE = '''
query($login: String!, $pageSize: Int!, $cursor: String) {
    user(login: $login) {
        followers(first: $pageSize, after: $cursor) {
            pageInfo {
                endCursor
                hasNextPage
            }
            nodes {
                login
                name
                databaseId
                followers {
                    totalCount
                }
            }
        }
    }
}
'''


@dataclass(frozen=True, order=True)
class Follower:
    follower_count: int
    login: str
    user_id: int
    name: str


class GraphQLError(Exception):
    pass


def run_query(handle: str, page_size: int, cursor: Optional[str], headers: dict) -> dict:
    payload = {
        "query": QUERY_TEMPLATE,
        "variables": {"login": handle, "pageSize": page_size, "cursor": cursor},
    }
    response = requests.post(
        "https://api.github.com/graphql",
        data=json.dumps(payload),
        headers=headers,
        timeout=30,
    )

    try:
        body = response.json()
    except ValueError:
        raise GraphQLError(
            f"Non-JSON response (status {response.status_code}): {response.text[:500]}"
        )

    if not response.ok:
        raise GraphQLError(f"HTTP {response.status_code}: {body.get('errors') or body}")
    if body.get("errors"):
        raise GraphQLError(f"GraphQL errors: {body['errors']}")
    if not body.get("data"):
        raise GraphQLError(f"Missing data in response: {body}")

    return body


def fetch_followers(handle: str, headers: dict, log) -> list:
    followers = []
    cursor = None
    retries = 0

    while True:
        try:
            body = run_query(handle, PAGE_SIZE, cursor, headers)
            retries = 0
        except (requests.RequestException, GraphQLError) as e:
            retries += 1
            if retries > MAX_RETRIES:
                log(f"Giving up after {MAX_RETRIES} retries: {e}")
                raise
            log(f"Error ({e}), retrying")
            sleep(5)
            continue

        res = body["data"]["user"]["followers"]

        for f in res["nodes"]:
            if f is None:
                continue
            login = f["login"]
            entry = Follower(
                follower_count=f["followers"]["totalCount"],
                login=login,
                user_id=f["databaseId"],
                name=f["name"] or login,
            )
            followers.append(entry)
            log(entry)

        if not res["pageInfo"]["hasNextPage"]:
            break
        cursor = res["pageInfo"]["endCursor"]

    return followers


def render_table(followers: list) -> str:
    out = "<table>\n"

    for i, follower in enumerate(followers):
        if i % TABLE_COLUMNS == 0:
            if i != 0:
                out += "  </tr>\n"
            out += "  <tr>\n"
        name = html_lib.escape(follower.name)
        login = html_lib.escape(follower.login)
        out += f'''    <td align="center">
      <a href="https://github.com/{login}">
        <img src="https://avatars2.githubusercontent.com/u/{follower.user_id}" width="100px;" alt="{login}"/>
      </a>
      <br />
      <a href="https://github.com/{login}">{name}</a>
    </td>
'''
    out += "  </tr>\n</table>"
    return out


def update_readme(readme_path: str, table_html: str) -> None:
    with open(readme_path, "r", encoding="utf-8") as readme:
        content = readme.read()

    new_content = re.sub(
        r"(?<=<!\-\-START_SECTION:top\-followers\-\->)[\s\S]*(?=<!\-\-END_SECTION:top\-followers\-\->)",
        lambda _: f"\n{table_html}\n",
        content,
    )

    with open(readme_path, "w", encoding="utf-8") as readme:
        readme.write(new_content)


def main():
    assert len(sys.argv) == 4, "Usage: getTopFollowers.py <handle> <token> <readmePath>"
    handle, token, readme_path = sys.argv[1], sys.argv[2], sys.argv[3]

    log = partial(print, flush=True)
    headers = {"Authorization": f"token {token}"}

    followers = fetch_followers(handle, headers, log)
    # Most-followed first; everyone is included
    followers = sorted(set(followers), reverse=True)

    update_readme(readme_path, render_table(followers))


if __name__ == "__main__":
    main()
