const dbItems = JSON.parse(document.getElementById('load-diagram-items').textContent);
    const diagramConfig = JSON.parse(
        document.getElementById('load-diagram-config')?.textContent || '{}'
    );
    const trailer = document.getElementById('trailer');
    const unplaced = document.getElementById('unplacedItems');
    const TRAILER_WIDTH_PX = 306;
    const referenceMatch = diagramConfig.reference_match || null;
    let blocks = [];
    let selectedBlock = null;
    let historyStates = [];
    let historyIndex = -1;
    const HISTORY_LIMIT = 50;
    const SNAP_GRID_PX = 6;
    const SNAP_THRESHOLD_PX = 6;

    function isLocked(block) {
        return block?.dataset.locked === 'true';
    }

    function updateEditingControls() {
        const undoButton = document.getElementById('undoDiagramButton');
        const redoButton = document.getElementById('redoDiagramButton');
        const rotateButton = document.getElementById('rotateItemButton');
        const lockButton = document.getElementById('lockItemButton');
        const selectionStatus = document.getElementById('diagram-selection-status');
        const canEditSelection = (
            selectedBlock &&
            selectedBlock.parentElement === trailer &&
            selectedBlock.dataset.type !== 'strap'
        );

        if (undoButton) undoButton.disabled = historyIndex <= 0;
        if (redoButton) redoButton.disabled = historyIndex >= historyStates.length - 1;
        if (rotateButton) {
            rotateButton.disabled = !canEditSelection || isLocked(selectedBlock);
        }
        if (lockButton) {
            lockButton.disabled = !canEditSelection;
            lockButton.innerHTML = isLocked(selectedBlock)
                ? '<i class="fas fa-lock-open"></i> Unlock'
                : '<i class="fas fa-lock"></i> Lock';
        }
        if (selectionStatus) {
            selectionStatus.textContent = canEditSelection
                ? `${selectedBlock.dataset.name || 'Item'}${isLocked(selectedBlock) ? ' — locked' : ''}`
                : 'Select an item to rotate or lock it.';
        }
    }

    function selectBlock(block) {
        if (selectedBlock) selectedBlock.classList.remove('item-selected');
        selectedBlock = block?.parentElement === trailer ? block : null;
        if (selectedBlock) selectedBlock.classList.add('item-selected');
        updateEditingControls();
    }

    function captureDiagramState() {
        const elements = [
            ...blocks,
            ...unplaced.querySelectorAll('.item-strap'),
            ...trailer.querySelectorAll('.item-strap')
        ]
            .filter((block, index, all) => all.indexOf(block) === index);
        return {
            blocks: elements.map(block => ({
                id: block.id,
                parent: block.parentElement === trailer ? 'trailer' : 'unplaced',
                className: block.className.replace(/\s*item-selected\b/g, ''),
                style: block.style.cssText,
                dataset: {...block.dataset},
                innerHTML: block.innerHTML
            })),
            minHeight: trailer.style.minHeight
        };
    }

    function recordHistory(label) {
        const state = captureDiagramState();
        const serialized = JSON.stringify(state);
        state.label = label;
        const current = historyStates[historyIndex];
        if (current && current.serialized === serialized) {
            updateEditingControls();
            return;
        }
        historyStates = historyStates.slice(0, historyIndex + 1);
        historyStates.push({state, serialized});
        if (historyStates.length > HISTORY_LIMIT) historyStates.shift();
        historyIndex = historyStates.length - 1;
        updateEditingControls();
    }

    function restoreDiagramState(entry) {
        if (!entry) return;
        selectBlock(null);
        const elementsById = new Map(
            [...blocks, ...unplaced.querySelectorAll('.item-strap'), ...trailer.querySelectorAll('.item-strap')]
                .map(block => [block.id, block])
        );
        entry.state.blocks.forEach(saved => {
            const block = elementsById.get(saved.id);
            if (!block) return;
            Object.keys(block.dataset).forEach(key => delete block.dataset[key]);
            Object.assign(block.dataset, saved.dataset);
            block.className = saved.className;
            block.style.cssText = saved.style;
            block.innerHTML = saved.innerHTML;
            (saved.parent === 'trailer' ? trailer : unplaced).appendChild(block);
        });
        trailer.style.minHeight = entry.state.minHeight;
        updateEditingControls();
        updateDiagramValidation();
    }

    function undoDiagram() {
        if (historyIndex <= 0) return;
        historyIndex -= 1;
        restoreDiagramState(historyStates[historyIndex]);
    }

    function redoDiagram() {
        if (historyIndex >= historyStates.length - 1) return;
        historyIndex += 1;
        restoreDiagramState(historyStates[historyIndex]);
    }

    function clearAlignmentGuides() {
        trailer.querySelectorAll('.alignment-guide').forEach(guide => guide.remove());
    }

    function showAlignmentGuides(verticalX, horizontalY) {
        clearAlignmentGuides();
        if (Number.isFinite(verticalX)) {
            const guide = document.createElement('div');
            guide.className = 'alignment-guide alignment-guide-vertical';
            guide.style.left = `${verticalX}px`;
            trailer.appendChild(guide);
        }
        if (Number.isFinite(horizontalY)) {
            const guide = document.createElement('div');
            guide.className = 'alignment-guide alignment-guide-horizontal';
            guide.style.top = `${horizontalY}px`;
            trailer.appendChild(guide);
        }
    }

    function nearestSnap(value, candidates) {
        let snapped = Math.round(value / SNAP_GRID_PX) * SNAP_GRID_PX;
        let distance = Math.abs(snapped - value);
        let guide = null;
        candidates.forEach(candidate => {
            const candidateDistance = Math.abs(candidate - value);
            if (candidateDistance <= SNAP_THRESHOLD_PX && candidateDistance < distance) {
                snapped = candidate;
                distance = candidateDistance;
                guide = candidate;
            }
        });
        return {value: snapped, guide};
    }

    function snapBlockPosition(block, left, top) {
        const width = Number(block.dataset.w) || 0;
        const height = Number(block.dataset.h) || 0;
        const others = Array.from(trailer.querySelectorAll('.item-block'))
            .filter(other => other !== block);
        const xCandidates = [0, TRAILER_WIDTH_PX - width];
        const yCandidates = [0];

        others.forEach(other => {
            const otherLeft = Number.parseFloat(other.style.left) || 0;
            const otherTop = Number.parseFloat(other.style.top) || 0;
            const otherWidth = Number(other.dataset.w) || 0;
            const otherHeight = Number(other.dataset.h) || 0;
            xCandidates.push(
                otherLeft,
                otherLeft + otherWidth - width,
                otherLeft + (otherWidth - width) / 2
            );
            yCandidates.push(
                otherTop,
                otherTop + otherHeight - height,
                otherTop + otherHeight + 4,
                otherTop - height - 4
            );
        });

        const snappedX = nearestSnap(left, xCandidates);
        const snappedY = nearestSnap(top, yCandidates);
        showAlignmentGuides(
            snappedX.guide === null ? null : snappedX.guide + width / 2,
            snappedY.guide === null ? null : snappedY.guide
        );
        return {
            left: Math.max(0, Math.min(TRAILER_WIDTH_PX - width, snappedX.value)),
            top: Math.max(0, snappedY.value)
        };
    }

    function blocksOverlap(first, second, left = null, top = null) {
        const firstLeft = left ?? (Number.parseFloat(first.style.left) || 0);
        const firstTop = top ?? (Number.parseFloat(first.style.top) || 0);
        const firstWidth = Number(first.dataset.w) || 0;
        const firstHeight = Number(first.dataset.h) || 0;
        const secondLeft = Number.parseFloat(second.style.left) || 0;
        const secondTop = Number.parseFloat(second.style.top) || 0;
        const secondWidth = Number(second.dataset.w) || 0;
        const secondHeight = Number(second.dataset.h) || 0;
        return (
            firstLeft < secondLeft + secondWidth &&
            firstLeft + firstWidth > secondLeft &&
            firstTop < secondTop + secondHeight &&
            firstTop + firstHeight > secondTop
        );
    }

    function findOpenTrailerPosition(block) {
        const width = Number(block.dataset.w) || 0;
        const height = Number(block.dataset.h) || 0;
        const maxLeft = Math.max(0, TRAILER_WIDTH_PX - width);
        const maxTop = Math.max(0, (Number(diagramConfig.trailer_length_px) || 1908) - height);
        const currentLeft = Number.parseFloat(block.style.left) || 0;
        const obstacles = Array.from(trailer.querySelectorAll('.item-block'))
            .filter(other => other !== block && other.dataset.type !== 'strap');
        let xCandidates;
        if (block.dataset.type === 'unit') {
            xCandidates = [0, 100];
        } else if (block.dataset.type === 'unit_lane_accessory') {
            xCandidates = [maxLeft];
        } else {
            xCandidates = [
                currentLeft,
                0,
                maxLeft,
                Math.max(0, (TRAILER_WIDTH_PX - width) / 2)
            ];
            for (let x = 0; x <= maxLeft; x += SNAP_GRID_PX) xCandidates.push(x);
        }
        xCandidates = [...new Set(xCandidates.map(
            value => Math.max(0, Math.min(maxLeft, value))
        ))];

        const preferredTops = obstacles
            .map(other => Number.parseFloat(other.style.top) || 0)
            .filter(top => top <= maxTop);
        const yCandidates = [...new Set(preferredTops)];
        for (let y = 0; y <= maxTop; y += 2) yCandidates.push(y);
        yCandidates.sort((a, b) => a - b);

        for (const top of yCandidates) {
            for (const left of xCandidates) {
                const collision = obstacles.some(other => {
                    if (
                        block.dataset.stackId &&
                        block.dataset.stackId === other.dataset.stackId
                    ) return false;
                    return blocksOverlap(block, other, left, top);
                });
                if (!collision) return {left, top};
            }
        }
        return null;
    }

    function resolveLockedOverlaps(packableBlocks, lockedBlocks) {
        if (!lockedBlocks.length) return;
        packableBlocks
            .filter(block => block.parentElement === trailer && block.dataset.type !== 'strap')
            .forEach(block => {
                if (!lockedBlocks.some(locked => blocksOverlap(block, locked))) return;
                const openPosition = findOpenTrailerPosition(block);
                if (openPosition) {
                    block.style.left = `${openPosition.left}px`;
                    block.style.top = `${openPosition.top}px`;
                }
            });
    }

    function placedEquipmentBottom() {
        return Array.from(trailer.querySelectorAll('.item-block'))
            .reduce(
                (bottom, block) => Math.max(
                    bottom,
                    (Number.parseFloat(block.style.top) || 0) +
                        (Number(block.dataset.h) || 0)
                ),
                0
            );
    }

    function getItemType(item) {
        const profile = item.transport_profile;
        return {
            cls: profile?.css_class || 'item-generic',
            w: profile?.width_px || 120,
            h: profile?.length_px || 144,
            type: profile?.type || 'other',
            stackLimit: profile?.stack_limit || 1
        };
    }

    function setBlockLabel(
        block,
        labelText,
        badgeText = '',
        calloutText = block.dataset.calloutText || ''
    ) {
        block.replaceChildren();

        const label = document.createElement('span');
        label.className = 'item-label';
        label.textContent = labelText;
        block.appendChild(label);

        if (badgeText) {
            const badge = document.createElement('small');
            badge.className = 'stack-count-badge';
            badge.textContent = badgeText;
            block.appendChild(badge);
        }

        if (calloutText) {
            const callout = document.createElement('small');
            callout.className = 'automatic-callout';
            callout.textContent = calloutText;
            block.appendChild(callout);
        }

        block.dataset.displayName = labelText;
        block.dataset.badgeText = badgeText;
        block.dataset.calloutText = calloutText;
    }

    let blockIdCounter = 0;
    dbItems.forEach(item => {
        const specs = getItemType(item);
        const quantity = Math.max(0, Math.trunc(Number(item.quantity) || 0));
        for (let unit = 0; unit < quantity; unit += 1) {
            const el = document.createElement('div');
            el.className = `item-block ${specs.cls}`;
            el.id = `block-${blockIdCounter}`;
            el.dataset.type = specs.type;
            el.dataset.w = specs.w;
            el.dataset.h = specs.h;
            el.dataset.stackLimit = specs.stackLimit || '';
            el.dataset.profileStatus = item.transport_profile?.status || 'missing';
            el.dataset.profileReference = item.transport_profile?.reference || '';
            el.dataset.sku = item.sku || '';
            el.dataset.name = item.master_name || item.item_name;
            el.dataset.crateColor = item.crate_color || '';
            el.dataset.unitCount = 1;
            el.dataset.weight = (Number(item.unit_weight_lbs) || 0);
            el.dataset.instructional = item.diagram_instruction ? 'true' : '';
            el.style.width = specs.w + 'px';
            el.style.height = specs.h + 'px';
            setBlockLabel(el, item.master_name || item.item_name);

            // Click to add to trailer
            el.onclick = function(e) {
                e.stopPropagation();
                if (el.parentElement === unplaced) {
                    trailer.appendChild(el);
                    el.style.position = 'absolute';
                    el.style.left = '10px';
                    el.style.top = '10px';
                    el.style.transform = 'scale(1)';
                    selectBlock(el);
                    recordHistory('Place item');
                } else {
                    selectBlock(el);
                }
            };

            // Drag logic
            el.onmousedown = function(e) {
                if (el.parentElement === unplaced) return;
                selectBlock(el);
                if (isLocked(el)) return;

                // Use scroll-aware page offsets and the element's actual parsed style position
                let currentLeft = parseFloat(el.style.left) || 0;
                let currentTop = parseFloat(el.style.top) || 0;
                let moved = false;

                let startX = e.pageX;
                let startY = e.pageY;

                function moveAt(pageX, pageY) {
                    let newL = currentLeft + (pageX - startX);
                    let newT = currentTop + (pageY - startY);
                    moved = moved || Math.abs(pageX - startX) > 1 || Math.abs(pageY - startY) > 1;
                    const snapped = snapBlockPosition(el, newL, newT);
                    newL = snapped.left;
                    newT = snapped.top;

                    el.style.left = newL + 'px';
                    el.style.top = newT + 'px';

                    // Dynamically expand trailer height
                    if (newT + parseInt(el.dataset.h) > trailer.offsetHeight) {
                        trailer.style.minHeight = (newT + parseInt(el.dataset.h) + 100) + 'px';
                    }
                }

                function onMouseMove(e) { moveAt(e.pageX, e.pageY); }
                document.addEventListener('mousemove', onMouseMove);

                el.onmouseup = function() {
                    document.removeEventListener('mousemove', onMouseMove);
                    clearAlignmentGuides();
                    el.onmouseup = null;
                    el.onmouseleave = null;
                    if (moved) recordHistory('Move item');
                };
                el.onmouseleave = el.onmouseup;
            };
            el.ondragstart = function() { return false; };
            el.ondblclick = function(e) {
                e.stopPropagation();
                selectBlock(el);
                rotateSelectedItem();
            };

            blocks.push(el);
            unplaced.appendChild(el);
            blockIdCounter++;
        }
    });

    // Add 4 Load Straps to the palette
    for(let i=1; i<=4; i++) {
        const strap = document.createElement('div');
        strap.className = 'item-block item-strap';
        strap.innerHTML = '<span></span>';
        strap.id = 'strap-' + i;
        strap.dataset.type = 'strap';
        strap.dataset.w = TRAILER_WIDTH_PX;
        strap.dataset.h = 12;
        strap.dataset.name = 'Load Strap';

        strap.onclick = function(e) {
            e.stopPropagation();
            if (strap.parentElement === unplaced) {
                trailer.appendChild(strap);
                strap.style.position = 'absolute';
                strap.style.left = '0px';
                strap.style.top = '10px';
                strap.style.width = TRAILER_WIDTH_PX + 'px';
                strap.style.height = '12px';
                selectBlock(strap);
                recordHistory('Place strap');
            } else {
                selectBlock(strap);
            }
        };

        strap.onmousedown = function(e) {
            if (strap.parentElement === unplaced) return;
            e.preventDefault(); // Prevent text selection/native drag during custom drag
            selectBlock(strap);

            let rect = strap.getBoundingClientRect();
            // Store the offset inside the strap where the user clicked
            let shiftY = e.clientY - rect.top;

            function moveAt(clientY) {
                let trailerRect = trailer.getBoundingClientRect();
                // Calculate new top based on cursor position minus initial offset minus trailer offset
                let newT = clientY - trailerRect.top - shiftY;

                // Keep inside trailer
                if(newT < 0) newT = 0;

                strap.style.top = newT + 'px';
            }

            function onMouseMove(e) { moveAt(e.clientY); }
            document.addEventListener('mousemove', onMouseMove);

            function onMouseUp() {
                document.removeEventListener('mousemove', onMouseMove);
                document.removeEventListener('mouseup', onMouseUp);
                recordHistory('Move strap');
            }
            document.addEventListener('mouseup', onMouseUp);
        };
        strap.ondragstart = function() { return false; };
        unplaced.appendChild(strap);
    }

    function placeBlock(block, left, top, zIndex = 1) {
        trailer.appendChild(block);
        block.style.position = 'absolute';
        block.style.transform = 'none';
        block.style.margin = '0';
        block.style.left = left + 'px';
        block.style.top = top + 'px';
        block.style.zIndex = String(zIndex);
    }

    function resizeBlock(block, width, height) {
        block.dataset.w = width;
        block.dataset.h = height;
        block.style.width = width + 'px';
        block.style.height = height + 'px';
    }

    function rotateSelectedItem() {
        if (
            !selectedBlock ||
            selectedBlock.parentElement !== trailer ||
            selectedBlock.dataset.type === 'strap' ||
            isLocked(selectedBlock)
        ) return;
        const oldWidth = Number(selectedBlock.dataset.w);
        const oldHeight = Number(selectedBlock.dataset.h);
        resizeBlock(selectedBlock, oldHeight, oldWidth);
        selectedBlock.dataset.orientation = (
            selectedBlock.dataset.orientation === 'rotated' ? 'default' : 'rotated'
        );
        const maxLeft = Math.max(0, TRAILER_WIDTH_PX - oldHeight);
        selectedBlock.style.left = `${Math.min(Number.parseFloat(selectedBlock.style.left) || 0, maxLeft)}px`;
        recordHistory('Rotate item');
        updateDiagramValidation();
    }

    function toggleSelectedItemLock() {
        if (
            !selectedBlock ||
            selectedBlock.parentElement !== trailer ||
            selectedBlock.dataset.type === 'strap'
        ) return;
        const locked = !isLocked(selectedBlock);
        selectedBlock.dataset.locked = locked ? 'true' : 'false';
        selectedBlock.classList.toggle('item-locked', locked);
        recordHistory(locked ? 'Lock item' : 'Unlock item');
        updateEditingControls();
    }

    function layoutPackedRows(items, startY, gap = 4) {
        let y = startY;
        let row = [];
        let rowWidth = 0;
        let rowHeight = 0;

        function flushRow() {
            if (!row.length) return;
            const usedWidth = rowWidth - gap;
            let left = Math.max(0, (TRAILER_WIDTH_PX - usedWidth) / 2);
            row.forEach((block) => {
                placeBlock(block, left, y);
                left += parseInt(block.dataset.w) + gap;
            });
            y += rowHeight + gap;
            row = [];
            rowWidth = 0;
            rowHeight = 0;
        }

        items.forEach((block) => {
            const width = parseInt(block.dataset.w);
            const height = parseInt(block.dataset.h);
            if (row.length && rowWidth + width > TRAILER_WIDTH_PX) flushRow();
            row.push(block);
            rowWidth += width + gap;
            rowHeight = Math.max(rowHeight, height);
        });
        flushRow();
        return y;
    }

    function itemQuantityKey(item) {
        const sku = String(item.sku || item.dataset?.sku || '').trim().toUpperCase();
        if (sku) return `sku:${sku}`;
        const name = String(
            item.master_name || item.item_name || item.dataset?.name || ''
        ).trim().toLowerCase().replace(/\s+/g, ' ');
        return `name:${name}`;
    }

    function getDiagramValidation() {
        const trailerWidth = Number(diagramConfig.trailer_width_px) || 306;
        const trailerLength = Number(diagramConfig.trailer_length_px) || 1908;
        const expectedWeight = Number(diagramConfig.expected_weight) || 0;
        const placedBlocks = Array.from(trailer.querySelectorAll('.item-block'));
        const equipmentBlocks = placedBlocks.filter(
            block => block.dataset.type !== 'strap'
        );
        const checks = [];

        const expectedQuantities = new Map();
        dbItems
            .filter(item => !item.diagram_instruction)
            .forEach((item) => {
                const key = itemQuantityKey(item);
                expectedQuantities.set(
                    key,
                    (expectedQuantities.get(key) || 0) + (Number(item.quantity) || 0)
                );
            });
        const placedQuantities = new Map();
        equipmentBlocks
            .filter(block => block.dataset.instructional !== 'true')
            .forEach((block) => {
                const key = itemQuantityKey(block);
                placedQuantities.set(
                    key,
                    (placedQuantities.get(key) || 0) +
                        Math.max(1, Number(block.dataset.unitCount) || 1)
                );
            });
        const quantityProblems = [];
        expectedQuantities.forEach((expected, key) => {
            const placed = placedQuantities.get(key) || 0;
            if (placed !== expected) quantityProblems.push(`${key}: ${placed}/${expected}`);
        });
        placedQuantities.forEach((placed, key) => {
            if (!expectedQuantities.has(key)) quantityProblems.push(`${key}: unexpected ${placed}`);
        });
        checks.push(quantityProblems.length
            ? {level: 'error', text: `${quantityProblems.length} material quantity mismatch(es)`}
            : {level: 'pass', text: 'All shipment quantities are represented'}
        );

        const expectedInstructionCount = dbItems
            .filter(item => item.diagram_instruction)
            .reduce((total, item) => total + (Number(item.quantity) || 0), 0);
        const placedInstructionCount = equipmentBlocks
            .filter(block => block.dataset.instructional === 'true')
            .reduce(
                (total, block) => total + Math.max(1, Number(block.dataset.unitCount) || 1),
                0
            );
        if (expectedInstructionCount) {
            checks.push(placedInstructionCount === expectedInstructionCount
                ? {level: 'pass', text: 'All instructed accessory items are represented'}
                : {
                    level: 'error',
                    text: `Instructional accessories ${placedInstructionCount}/${expectedInstructionCount}`
                }
            );
        }

        const placedWeight = equipmentBlocks.reduce(
            (total, block) => total + (Number(block.dataset.weight) || 0),
            0
        );
        if (expectedWeight <= 0) {
            checks.push({level: 'warning', text: 'BOL weight is not available for comparison'});
        } else {
            const weightMatches = Math.abs(placedWeight - expectedWeight) <= 1;
            checks.push(weightMatches
                ? {level: 'pass', text: `Diagram weight matches BOL (${placedWeight.toLocaleString()} lb)`}
                : {
                    level: 'error',
                    text: `Diagram weight ${placedWeight.toLocaleString()} lb / BOL ${expectedWeight.toLocaleString()} lb`
                }
            );
        }

        const outOfBounds = placedBlocks.filter((block) => {
            const x = Number.parseFloat(block.style.left);
            const y = Number.parseFloat(block.style.top);
            const width = Number(block.dataset.w) || 0;
            const height = Number(block.dataset.h) || 0;
            return (
                !Number.isFinite(x) || !Number.isFinite(y) ||
                x < 0 || y < 0 ||
                x + width > trailerWidth ||
                y + height > trailerLength
            );
        });
        checks.push(outOfBounds.length
            ? {level: 'error', text: `${outOfBounds.length} item(s) extend outside the trailer`}
            : {level: 'pass', text: 'All items are inside the 102-inch × 53-foot trailer'}
        );

        const stackViolations = equipmentBlocks.filter((block) => {
            const stackLimit = Number(block.dataset.stackLimit) || 0;
            const stackCount = Number(block.dataset.stackCount) || 1;
            return stackLimit > 0 && stackCount > stackLimit;
        });
        checks.push(stackViolations.length
            ? {
                level: 'error',
                text: `${stackViolations.length} item stack(s) exceed the verified stack limit`
            }
            : {level: 'pass', text: 'All grouped stacks stay within verified limits'}
        );

        const requiresStrap = diagramConfig.load_instructions?.some(
            instruction => instruction.instruction_type === 'restraint'
        );
        const hasStrap = placedBlocks.some(block => block.dataset.type === 'strap');
        if (requiresStrap) {
            checks.push(hasStrap
                ? {level: 'pass', text: 'Required load strap is present'}
                : {level: 'error', text: 'Required load strap is missing'}
            );
        }

        const missingProfiles = dbItems.filter(
            item => !item.diagram_instruction && !item.transport_profile
        );
        checks.push(missingProfiles.length
            ? {
                level: 'warning',
                text: `${missingProfiles.length} shipment material line(s) lack a verified transport profile`
            }
            : {level: 'pass', text: 'All shipment materials have verified transport profiles'}
        );

        const manualReview = (
            Array.isArray(diagramConfig.load_instructions)
                ? diagramConfig.load_instructions
                : []
        ).find(instruction => instruction.instruction_type === 'manual_review');
        if (manualReview) {
            checks.push({
                level: 'warning',
                text: manualReview.source_text || 'Manager review is required'
            });
        }

        return {
            checks,
            missingProfileCount: missingProfiles.length,
            errorCount: checks.filter(check => check.level === 'error').length,
            warningCount: checks.filter(check => check.level === 'warning').length
        };
    }

    function getConfidence(result) {
        if (result.missingProfileCount) {
            return {
                status: 'Missing dimensional data',
                cssClass: 'confidence-missing',
                detail: 'At least one shipment material lacks a verified transport footprint.'
            };
        }
        if (result.errorCount || result.warningCount) {
            return {
                status: 'Needs manual review',
                cssClass: 'confidence-review',
                detail: 'Resolve the validation findings or have a manager review the arrangement.'
            };
        }
        if (referenceMatch) {
            return {
                status: 'Verified reference match',
                cssClass: 'confidence-reference',
                detail: `${referenceMatch.name} · ${referenceMatch.reference}`
            };
        }
        return {
            status: 'Validated material pattern',
            cssClass: 'confidence-pattern',
            detail: 'All materials are profiled and the arrangement passes the current packing rules.'
        };
    }

    function updateDiagramValidation() {
        const panel = document.getElementById('diagram-validation-panel');
        const summary = document.getElementById('diagram-validation-summary');
        const saveButton = document.getElementById('saveDiagramButton');
        if (!panel || !summary) return {valid: true, checks: []};

        const result = getDiagramValidation();
        panel.replaceChildren();
        const iconByLevel = {pass: '✓', warning: '!', error: '×'};
        result.checks.forEach((check) => {
            const row = document.createElement('div');
            row.className = 'validation-check';
            const icon = document.createElement('strong');
            icon.className = `validation-check-${check.level}`;
            icon.textContent = iconByLevel[check.level];
            const text = document.createElement('span');
            text.textContent = check.text;
            row.append(icon, text);
            panel.appendChild(row);
        });

        summary.className = 'validation-summary';
        if (result.errorCount) {
            summary.classList.add('validation-error');
            summary.textContent = `${result.errorCount} error${result.errorCount === 1 ? '' : 's'}`;
        } else if (result.warningCount) {
            summary.classList.add('validation-warning');
            summary.textContent = `${result.warningCount} warning${result.warningCount === 1 ? '' : 's'}`;
        } else {
            summary.classList.add('validation-pass');
            summary.textContent = 'Ready';
        }
        if (saveButton) saveButton.disabled = result.errorCount > 0;
        const confidence = getConfidence(result);
        const confidenceSummary = document.getElementById('diagram-confidence-summary');
        const confidenceDetail = document.getElementById('diagram-confidence-detail');
        const confidenceInput = document.getElementById('confidence_status');
        const referenceInput = document.getElementById('reference_match');
        if (confidenceSummary) {
            confidenceSummary.className = `confidence-status ${confidence.cssClass}`;
            confidenceSummary.textContent = confidence.status;
        }
        if (confidenceDetail) confidenceDetail.textContent = confidence.detail;
        if (confidenceInput) confidenceInput.value = confidence.status;
        if (referenceInput) referenceInput.value = referenceMatch?.name || '';
        return {
            ...result,
            confidence,
            valid: result.errorCount === 0
        };
    }

    function autoLayout() {
        const lockedBlocks = blocks.filter(
            block => isLocked(block) && block.parentElement === trailer
        );
        const packableBlocks = blocks.filter(block => !isLocked(block));
        let currentY = layoutPackedRows(packableBlocks, 10);
        resolveLockedOverlaps(packableBlocks, lockedBlocks);
        currentY = Math.max(currentY, placedEquipmentBottom());

        const requiresStrap = diagramConfig.load_instructions?.some(
            instruction => instruction.instruction_type === 'restraint'
        );
        if (requiresStrap && !trailer.querySelector('.item-strap')) {
            const strap = unplaced.querySelector('.item-strap');
            if (strap) {
                placeBlock(strap, 0, Math.min(currentY, 1896), 10);
                setBlockLabel(strap, 'STRAP ACROSS');
                currentY += 12;
            }
        }

        trailer.style.minHeight = (currentY + 100) + 'px';
        updateDiagramValidation();
        recordHistory(lockedBlocks.length ? 'Auto-Pack unlocked items' : 'Auto-Pack items');
    }

    window.addEventListener('DOMContentLoaded', () => {
        const urlParams = new URLSearchParams(window.location.search);
        if (diagramConfig.auto_regenerate || urlParams.get('autopack') === 'true') {
            setTimeout(() => {
                if (!diagramConfig.auto_regenerate) {
                    document.getElementsByName('diagram_name')[0].value = "Auto-Packed Load Diagram";
                }
                autoLayout();
                saveDiagram();
            }, 500); // short delay to ensure DOM is ready and trailer elements initialized
        }
    });


    // DOT Cargo Axle Weight Formula Calculator
    setInterval(() => {
        updateDiagramValidation();
        let totalWeight = 0;
        let weightedYSum = 0;

        // Federal Bridge Formula approximation for cargo transfer:
        // Assume 53ft trailer. 1 inch = 3px. 1 foot = 36px.
        // Kingpin is typically 3 ft from the nose.
        const kingpin_y_px = 3 * 36;

        // Trailer tandems are typically centered ~43 ft from the nose.
        const tandems_y_px = 43 * 36;

        // Distance between kingpin and tandems (the moment arm length) = 40 ft.
        const wheelbase_px = tandems_y_px - kingpin_y_px;

        let cargo_on_tandems = 0;
        let cargo_on_drives = 0;

        Array.from(trailer.children).forEach(child => {
            if (child.classList.contains('item-block')) {
                let w = parseFloat(child.dataset.weight || 0);
                if (w > 0) {
                    let y = parseFloat(child.style.top.replace('px','')) || 0;
                    let h = parseFloat(child.dataset.h) || parseInt(child.style.height) || 0;

                    // Physical center of the item
                    let center_y_px = y + (h / 2);

                    totalWeight += w;
                    weightedYSum += (w * center_y_px);

                    // Moment arm calculation for this specific item
                    let distance_from_kingpin = center_y_px - kingpin_y_px;

                    // Ratio of weight transferred to the rear trailer tandems
                    let tandem_ratio = distance_from_kingpin / wheelbase_px;
                    let item_tandem_weight = w * tandem_ratio;

                    // The rest is supported by the kingpin (tractor drives)
                    let item_drive_weight = w - item_tandem_weight;

                    cargo_on_tandems += item_tandem_weight;
                    cargo_on_drives += item_drive_weight;
                }
            }
        });

        let status = document.getElementById('cg-status');

        if (totalWeight === 0) {
            document.getElementById('cg-total-weight').innerText = '0 lbs';
            document.getElementById('cg-distance').innerText = '0.0 ft from nose';
            document.getElementById('cg-lbs-drives').innerText = '0';
            document.getElementById('cg-lbs-tandems').innerText = '0';
            document.getElementById('cg-bar-drives').style.width = '50%';
            document.getElementById('cg-bar-tandems').style.width = '50%';

            status.style.background = 'var(var(--bg-raised))';
            status.style.color = 'var(--text-muted)';
            status.innerHTML = 'Add items to calculate';
            return;
        }

        document.getElementById('cg-total-weight').innerText = totalWeight.toLocaleString(undefined, {maximumFractionDigits:0}) + ' lbs';

        // Calculate overall CG
        let cg_y_px = weightedYSum / totalWeight;
        let cg_feet_from_nose = cg_y_px / 36;
        document.getElementById('cg-distance').innerText = cg_feet_from_nose.toFixed(1) + ' ft from nose';

        // Update DOM pounds
        document.getElementById('cg-lbs-drives').innerText = Math.round(cargo_on_drives).toLocaleString();
        document.getElementById('cg-lbs-tandems').innerText = Math.round(cargo_on_tandems).toLocaleString();

        // Calculate percentages for the UI bar
        let tandem_pct = Math.round((cargo_on_tandems / totalWeight) * 100);
        tandem_pct = Math.max(0, Math.min(100, tandem_pct)); // visual clamp
        let drive_pct = 100 - tandem_pct;

        document.getElementById('cg-bar-drives').style.width = drive_pct + '%';
        document.getElementById('cg-bar-tandems').style.width = tandem_pct + '%';

        // Strict DOT Compliance Logic
        // Max legal axle weights are generally 34k for drives and 34k for tandems.
        // Assuming ~16k empty tractor drives and ~12k empty trailer tandems,
        // the max safe *CARGO* payload on a single axle group is roughly 22,500 lbs.
        const MAX_CARGO_PER_AXLE = 22500;

        if (totalWeight > 45000) {
            status.style.background = '#fef2f2'; // light red
            status.style.color = '#991b1b'; // dark red
            status.innerHTML = '<i class="fa-solid fa-triangle-exclamation"></i> OVERWEIGHT (> 45K)';
        } else if (cargo_on_tandems > MAX_CARGO_PER_AXLE) {
            status.style.background = '#fffbeb'; // light amber
            status.style.color = '#b45309'; // dark amber
            status.innerHTML = '<i class="fa-solid fa-triangle-exclamation"></i> HEAVY ON TANDEMS (>' + (MAX_CARGO_PER_AXLE/1000).toFixed(1) + 'k lbs)';
        } else if (cargo_on_drives > MAX_CARGO_PER_AXLE) {
            status.style.background = '#fffbeb'; // light amber
            status.style.color = '#b45309'; // dark amber
            status.innerHTML = '<i class="fa-solid fa-triangle-exclamation"></i> HEAVY ON DRIVES (>' + (MAX_CARGO_PER_AXLE/1000).toFixed(1) + 'k lbs)';
        } else {
            status.style.background = '#ecfdf5'; // light green
            status.style.color = '#065f46'; // dark green
            status.innerHTML = '<i class="fa-solid fa-check-circle"></i> DOT COMPLIANT';
        }

    }, 500);

    function saveDiagram() {
        if (!updateDiagramValidation().valid) return;
        let posData = [];
        Array.from(trailer.children).forEach(child => {
            if (child.classList.contains('item-block')) {
                posData.push({
                    name: child.dataset.name,
                    sku: child.dataset.sku || '',
                    unit_count: Number(child.dataset.unitCount || 1),
                    x: child.style.left.replace('px',''),
                    y: child.style.top.replace('px',''),
                    w: child.dataset.w,
                    h: child.dataset.h,
                    weight: child.dataset.weight || 0,
                    cls: child.className.replace(/\s*item-selected\b/g, ''),
                    display_name: child.dataset.displayName || '',
                    badge_text: child.dataset.badgeText || '',
                    stack_id: child.dataset.stackId || '',
                    stack_count: Number(child.dataset.stackCount || 1),
                    stack_position: child.dataset.stackPosition || '',
                    instructional: child.dataset.instructional === 'true',
                    profile_status: child.dataset.profileStatus || '',
                    profile_reference: child.dataset.profileReference || '',
                    max_across: Number(child.dataset.maxAcross || 0),
                    stack_limit: Number(child.dataset.stackLimit || 0),
                    callout_text: child.dataset.calloutText || '',
                    locked: child.dataset.locked === 'true',
                    orientation: child.dataset.orientation || 'default',
                    innerHTML: child.innerHTML
                });
            }
        });
        document.getElementById('positions_data').value = JSON.stringify(posData);
        document.getElementById('saveForm').submit();
    }

    document.getElementById('autoLayoutButton')?.addEventListener('click', autoLayout);
    document.getElementById('saveDiagramButton')?.addEventListener('click', saveDiagram);
    document.getElementById('undoDiagramButton')?.addEventListener('click', undoDiagram);
    document.getElementById('redoDiagramButton')?.addEventListener('click', redoDiagram);
    document.getElementById('rotateItemButton')?.addEventListener('click', rotateSelectedItem);
    document.getElementById('lockItemButton')?.addEventListener('click', toggleSelectedItemLock);
    trailer.addEventListener('click', event => {
        if (event.target === trailer) selectBlock(null);
    });
    document.addEventListener('keydown', event => {
        const modifier = event.ctrlKey || event.metaKey;
        if (!modifier) return;
        if (event.key.toLowerCase() === 'z') {
            event.preventDefault();
            if (event.shiftKey) redoDiagram();
            else undoDiagram();
        } else if (event.key.toLowerCase() === 'y') {
            event.preventDefault();
            redoDiagram();
        }
    });
    recordHistory('Initial layout');
