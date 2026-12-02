<?php
// This file is part of Moodle - https://moodle.org/
// SPDX-License-Identifier: GPL-3.0-or-later

namespace block_good\local;

/**
 * Data access.
 *
 * @package    block_good
 * @copyright  2026 Example Author
 * @license    https://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */
class repository {
    /**
     * Newest item of a user.
     *
     * @param int $userid
     * @return \stdClass|null
     */
    public static function newest_item(int $userid): ?\stdClass {
        global $DB;
        $limit = (int) get_config('block_good', 'limit');
        $records = $DB->get_records_sql(
            "SELECT * FROM {block_good_items} WHERE userid = ? ORDER BY timecreated DESC",
            [$userid],
            0,
            max(1, $limit)
        );
        return $records ? reset($records) : null;
    }
}
