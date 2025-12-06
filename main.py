import configparser
import urllib.request
from xml.etree import ElementTree as ET
from urllib.error import URLError, HTTPError
from collections import deque, defaultdict
import subprocess

# ==============================
# Конфигурация
# ==============================
CONFIG_FILE = 'config.ini'

# ==============================
# Парсинг Maven POM
# ==============================
MAVEN_NS = {'m': 'http://maven.apache.org/POM/4.0.0'}

def build_pom_url(group_id, artifact_id, version, base_url):
    path = group_id.replace('.', '/')
    filename = f"{artifact_id}-{version}.pom"
    return f"{base_url.rstrip('/')}/{path}/{artifact_id}/{version}/{filename}"

def fetch_pom_content(pom_url):
    try:
        with urllib.request.urlopen(pom_url, timeout=10) as response:
            if response.getcode() != 200:
                raise RuntimeError(f"HTTP {response.getcode()}")
            return response.read().decode('utf-8')
    except HTTPError as e:
        if e.code == 404:
            raise FileNotFoundError(f"POM не найден: {pom_url}")
        else:
            raise RuntimeError(f"HTTP {e.code}")
    except URLError as e:
        raise RuntimeError(f"Сетевая ошибка: {e.reason}")

def parse_dependencies(pom_xml):
    try:
        root = ET.fromstring(pom_xml)
    except ET.ParseError as e:
        raise ValueError(f"Некорректный XML: {e}")

    dependencies = []
    deps_section = root.find('.//m:dependencies', MAVEN_NS)
    if deps_section is not None:
        for dep in deps_section.findall('m:dependency', MAVEN_NS):
            group = dep.find('m:groupId', MAVEN_NS)
            artifact = dep.find('m:artifactId', MAVEN_NS)
            version_elem = dep.find('m:version', MAVEN_NS)
            g = (group.text or '').strip() if group is not None else ''
            a = (artifact.text or '').strip() if artifact is not None else ''
            v = (version_elem.text or '').strip() if version_elem is not None else ''
            if g and a and '${' not in v:
                dependencies.append((g, a, v if v else 'unknown'))
    return dependencies

# ==============================
# Парсинг offline-графа
# ==============================
def parse_offline_graph(file_path):
    if not os.path.isfile(file_path):
        raise FileNotFoundError(f"Файл не найден: {file_path}")
    graph = {}
    with open(file_path, 'r', encoding='utf-8') as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if ':' not in line:
                raise ValueError(f"Неверный формат в строке {line_num}")
            node, deps_part = line.split(':', 1)
            node = node.strip()
            if not node:
                raise ValueError(f"Пустое имя узла в строке {line_num}")
            deps = deps_part.split() if deps_part.strip() else []
            graph[node] = deps
    return graph

# ==============================
# Построение графа зависимостей
# ==============================
def resolve_dependencies_online(start_group, start_artifact, start_version, repo_url):
    graph = {}
    visited = set()
    queue = deque()
    root_key = f"{start_group}:{start_artifact}:{start_version}"
    queue.append((start_group, start_artifact, start_version))
    visited.add(root_key)

    while queue:
        g, a, v = queue.popleft()
        current_key = f"{g}:{a}:{v}"
        try:
            pom_url = build_pom_url(g, a, v, repo_url)
            pom_content = fetch_pom_content(pom_url)
            direct_deps = parse_dependencies(pom_content)
        except Exception as e:
            print(f"⚠️ Пропущена зависимость {current_key}: {e}", file=sys.stderr)
            graph[current_key] = []
            continue

        deps_list = []
        for dg, da, dv in direct_deps:
            dep_key = f"{dg}:{da}:{dv}"
            deps_list.append(dep_key)
            if dep_key not in visited:
                visited.add(dep_key)
                queue.append((dg, da, dv))
        graph[current_key] = deps_list
    return graph

def resolve_dependencies_offline(start_node, graph_file):
    base_graph = parse_offline_graph(graph_file)
    if start_node not in base_graph:
        raise ValueError(f"Начальный узел '{start_node}' отсутствует")
    graph = {}
    visited = set([start_node])
    queue = deque([start_node])
    while queue:
        node = queue.popleft()
        deps = base_graph.get(node, [])
        graph[node] = deps
        for dep in deps:
            if dep not in visited:
                visited.add(dep)
                queue.append(dep)
    return graph

# ==============================
# Топологическая сортировка
# ==============================
def topological_sort(graph):
    in_degree = defaultdict(int)
    all_nodes = set(graph.keys())
    for deps in graph.values():
        all_nodes.update(deps)
    for node in all_nodes:
        in_degree[node] = 0

    adj = defaultdict(list)
    for node, deps in graph.items():
        for dep in deps:
            adj[dep].append(node)
            in_degree[node] += 1

    queue = deque([node for node in all_nodes if in_degree[node] == 0])
    topo_order = []
    while queue:
        node = queue.popleft()
        topo_order.append(node)
        for neighbor in adj[node]:
            in_degree[neighbor] -= 1
            if in_degree[neighbor] == 0:
                queue.append(neighbor)

    if len(topo_order) != len(all_nodes):
        raise ValueError("Обнаружена циклическая зависимость")
    return topo_order

# ==============================
# Визуализация
# ==============================
def generate_d2_code(graph):
    lines = ["direction: right", ""]
    added = set()
    for node, deps in graph.items():
        for dep in deps:
            edge = f'"{node}" -> "{dep}"'
            if edge not in added:
                lines.append(edge)
                added.add(edge)
    return "\n".join(lines)


import os
import sys
import subprocess


def render_d2_to_svg(d2_code, output_path="dependencies.svg"):

    possible_paths = [
        "/opt/homebrew/bin/d2",
        "/usr/local/bin/d2",
        "d2"
    ]

    d2_executable = None
    for path in possible_paths:
        if path == "d2":
            d2_executable = "d2"
            break
        if os.path.isfile(path) and os.access(path, os.X_OK):
            d2_executable = path
            break

    if d2_executable is None:
        print("ℹ️ Утилита 'd2' не найдена. Установите: https://d2lang.com", file=sys.stderr)
        return False

    try:
        result = subprocess.run(
            [d2_executable, "-"],
            input=d2_code,
            text=True,
            capture_output=True,
            check=True,
            encoding="utf-8"
        )
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(result.stdout)
        print(f"  Диаграмма сохранена: {os.path.abspath(output_path)}")
        return True
    except subprocess.CalledProcessError as e:
        stderr = e.stderr if e.stderr else "no error details"
        print(f" Ошибка D2: {stderr}", file=sys.stderr)
        return False
    except FileNotFoundError:
        print("ℹ️ Утилита 'd2' не найдена. Установите: https://d2lang.com", file=sys.stderr)
        return False

def print_ascii_tree_offline(graph, root, visited=None, prefix=""):
    if visited is None:
        visited = set()
    if root in visited:
        print(f"{prefix}└─ {root} (цикл)")
        return
    visited.add(root)
    deps = graph.get(root, [])
    for i, dep in enumerate(deps):
        is_last = i == len(deps) - 1
        connector = "└─ " if is_last else "├─ "
        print(f"{prefix}{connector}{dep}")
        if dep not in visited:
            extend = "    " if is_last else "│   "
            print_ascii_tree_offline(graph, dep, visited.copy(), prefix + extend)

def print_ascii_tree_online(graph, root, visited=None, depth=0, max_depth=3):
    if visited is None:
        visited = set()
    if depth > max_depth or root in visited:
        indent = "    " * depth
        msg = "..." if depth > max_depth else "... (цикл)"
        print(f"{indent}└─ {msg}")
        return
    visited.add(root)
    deps = graph.get(root, [])
    for i, dep in enumerate(deps):
        indent = "    " * depth
        connector = "└─ " if i == len(deps) - 1 else "├─ "
        print(f"{indent}{connector}{dep}")
        print_ascii_tree_online(graph, dep, visited.copy(), depth + 1, max_depth)

# ==============================
# Валидация конфигурации
# ==============================
def validate_config(config_path):
    if not os.path.isfile(config_path):
        raise FileNotFoundError(f"Файл конфигурации не найден: {config_path}")

    config = configparser.ConfigParser()
    config.read(config_path, encoding='utf-8')

    try:
        name = config.get('Package', 'name')
        version = config.get('Package', 'version', fallback='')
        url = config.get('Repository', 'url')
        mode = config.get('Repository', 'mode')
        tree = config.get('Output', 'tree')
    except (configparser.NoSectionError, configparser.NoOptionError) as e:
        raise ValueError(f"Ошибка в конфиге: {e}")

    if mode not in ('online', 'offline'):
        raise ValueError("Режим должен быть 'online' или 'offline'")

    if mode == 'offline':
        if not (name.strip().isalpha() and name.strip().isupper() and len(name.strip()) == 1):
            raise ValueError("Offline: имя — одна заглавная буква (A, B, ...)")
        if not os.path.isfile(url):
            raise ValueError(f"Файл графа не найден: {url}")
    else:
        if ':' not in name or name.count(':') < 1:
            raise ValueError("Online: имя в формате 'groupId:artifactId'")
        if not version:
            raise ValueError("Версия обязательна в online-режиме")
        if not url.startswith(('http://', 'https://')):
            raise ValueError("URL должен начинаться с http:// или https://")

    if tree.lower() not in ('true', 'false', '1', '0'):
        raise ValueError("tree должен быть true/false")

    result = {
        'package_name': name,
        'version': version,
        'repository_url': url,
        'mode': mode,
        'output_tree': tree.lower() in ('true', '1')
    }
    if mode == 'online':
        parts = name.split(':', 1)
        result['group_id'] = parts[0]
        result['artifact_id'] = parts[1]
    return result

# ==============================
# Основная программа
# ==============================
def main():
    try:
        config = validate_config(CONFIG_FILE)
        print("Параметры конфигурации:")
        for k, v in config.items():
            print(f"{k} = {v}")
        print()

        # Этап 2/3: сбор графа
        if config['mode'] == 'online':
            graph = resolve_dependencies_online(
                config['group_id'],
                config['artifact_id'],
                config['version'],
                config['repository_url']
            )
        else:
            graph = resolve_dependencies_offline(
                config['package_name'],
                config['repository_url']
            )

        print("Граф зависимостей:")
        for node, deps in graph.items():
            print(f"{node} → {deps if deps else '[]'}")

        # Этап 4: порядок загрузки
        try:
            order = topological_sort(graph)
            print("\nПорядок загрузки (топосортировка):")
            for i, node in enumerate(order, 1):
                print(f"{i}. {node}")
        except ValueError as e:
            print(f"\n⚠️ {e}")

        # Этап 5: визуализация
        d2_code = generate_d2_code(graph)
        print("\n=== D2-диаграмма ===")
        print(d2_code)

        render_d2_to_svg(d2_code)

        if config['output_tree']:
            print("\n=== ASCII-дерево ===")
            if config['mode'] == 'offline':
                print(config['package_name'])
                print_ascii_tree_offline(graph, config['package_name'])
            else:
                root = f"{config['group_id']}:{config['artifact_id']}:{config['version']}"
                print(root)
                print_ascii_tree_online(graph, root)

    except Exception as e:
        print(f"Ошибка: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == '__main__':
    main()